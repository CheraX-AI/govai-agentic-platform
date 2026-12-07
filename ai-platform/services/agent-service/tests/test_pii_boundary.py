"""Inspect real SDK HTTP bodies without contacting external AI services."""

import asyncio
import json
from pathlib import Path

import httpx
import httpx2
import openai
import pytest
from helpers import make_settings
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agents.knowledge_agent.prompts import build_rag_messages
from app.context.extractor import ContextExtractor
from app.context.models import ConversationContext
from app.context.summarizer import Summarizer
from app.intent.router import IntentRouter
from app.llm.exceptions import LLMError, LLMRequestError
from app.llm.provider import (
    LLMProvider,
    astream_llm,
    invoke_llm,
    invoke_llm_in_time,
    stream_llm,
    to_llm_error,
)
from app.tools.knowledge_rag_client import (
    KnowledgeRagClient,
    RagClientSettings,
    trace_inputs,
)

PERSONAL = "199512345678 N1234567 0771234567 synthetic@example.test"
ORIGINALS = PERSONAL.split()

FIXTURES = json.loads(
    (Path(__file__).resolve().parents[3] / "shared/safety_cases.json").read_text(
        encoding="utf-8"
    )
)


# The real client serializes a real provider payload; a mock transport intercepts
# that HTTP request. No external endpoint, real credentials or citizen data are used.


def provider_with_transport(
    payloads, reply="The approved guidance.", fail_first=False, complete=True
):
    def receive(request):
        body = json.loads(request.content)
        payloads.append(body)
        if fail_first and len(payloads) == 1:
            return httpx2.Response(503, json={"error": {"message": PERSONAL}})
        if body.get("stream"):
            chunks = [
                {"id": "test", "choices": [{"index": 0, "delta": {"content": reply}}]},
            ]
            if complete:
                chunks.append(
                    {
                        "id": "test",
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    }
                )
            stream = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            return httpx2.Response(
                200,
                text=stream + "data: [DONE]\n\n",
                headers={"Content-Type": "text/event-stream"},
            )
        return httpx2.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "model": "synthetic-model",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": reply},
                    }
                ],
            },
        )

    transport = httpx2.MockTransport(receive)
    client = httpx2.Client(transport=transport)
    async_client = httpx2.AsyncClient(transport=transport)
    settings = make_settings()
    model = ChatOpenAI(
        model=settings.model,
        api_key=settings.api_key,
        base_url=settings.endpoint,
        max_retries=0,
        http_client=client,
        http_async_client=async_client,
        use_responses_api=False,
    )
    return LLMProvider(chat_model=model, settings=settings)


def assert_masked(payloads):
    assert payloads
    serialized = json.dumps(payloads, ensure_ascii=False)
    for original in ORIGINALS:
        assert original not in serialized
    for placeholder in ("[NIC]", "[PASSPORT]", "[PHONE]", "[EMAIL]"):
        assert placeholder in serialized


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda case: case["id"])
@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
def test_versioned_language_cases_reach_the_actual_chat_payload_safely(case, mode):
    payloads = []
    provider = provider_with_transport(payloads)
    messages = [
        HumanMessage(content=case["text"]),
        AIMessage(content="Earlier context: " + case["text"]),
        HumanMessage(content="Explain the synthetic document procedure."),
    ]
    if mode == "invoke":
        invoke_llm(provider, messages)
    elif mode == "stream":
        stream_llm(provider, messages, lambda text: None)
    else:
        asyncio.run(astream_llm(provider, messages, lambda text: None))
    wire = json.dumps(payloads, ensure_ascii=False)
    assert payloads, "No provider request was intercepted"
    assert all(value not in wire for value in case["originals"]), (
        "PII reached provider payload"
    )
    assert all(value in wire for value in case["placeholders"]), (
        "Expected typed masking missing"
    )
    if not case["originals"]:
        assert case["text"] in wire, "Ordinary guidance changed unexpectedly"


class CaptureLabels(BaseCallbackHandler):
    def __init__(self):
        self.labels = None

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.labels = (kwargs.get("metadata"), kwargs.get("tags"))


@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
def test_provider_masks_all_messages_and_labels_in_actual_request(mode):
    payloads = []
    provider = provider_with_transport(payloads)
    messages = [
        SystemMessage(content="Retrieved source " + PERSONAL),
        HumanMessage(content="Earlier message " + PERSONAL),
        AIMessage(content="Earlier answer " + PERSONAL),
        HumanMessage(content="How do I renew? " + PERSONAL),
    ]
    callback = CaptureLabels()
    config = {
        "metadata": {
            "nested": {"question": PERSONAL},
            "identity": {"passportNumber": "AB123456789", "phone_number": 771234567},
        },
        "tags": [PERSONAL],
        "callbacks": [callback],
    }
    if mode == "invoke":
        invoke_llm(provider, messages, config=config)
    elif mode == "stream":
        stream_llm(provider, messages, lambda text: None, config=config)
    else:
        asyncio.run(astream_llm(provider, messages, lambda text: None, config=config))
    assert_masked(payloads)
    assert all(original not in str(callback.labels) for original in ORIGINALS)
    assert "AB123456789" not in str(callback.labels)
    assert "771234567" not in str(callback.labels)
    assert PERSONAL in messages[0].content
    assert config["metadata"]["nested"]["question"] == PERSONAL


def test_rag_sources_labels_context_and_history_reach_provider_masked():
    payloads = []
    source = {"chunk_id": "doc:0", "text": PERSONAL, "document_title": PERSONAL}
    messages = build_rag_messages(
        "Renew my document " + PERSONAL,
        [source],
        [HumanMessage(content=PERSONAL)],
        ConversationContext(active_service=PERSONAL),
    )
    invoke_llm(provider_with_transport(payloads), messages)
    assert_masked(payloads)


@pytest.mark.parametrize("operation", ["intent", "context", "summary"])
def test_other_ai_operations_use_the_same_outbound_boundary(operation):
    payloads = []
    replies = {
        "intent": '{"intent":"service_request","reply":null}',
        "context": '{"active_service":"passport","user_intent":"procedure"}',
        "summary": "The citizen asked about renewing a passport and the required documents.",
    }
    provider = provider_with_transport(payloads, replies[operation])
    if operation == "intent":
        IntentRouter(provider).decide("How do I renew? " + PERSONAL)
    elif operation == "context":
        ContextExtractor(provider).extract(
            ConversationContext(), "How do I renew? " + PERSONAL
        )
    else:
        Summarizer(provider, 100).summarize(None, [[HumanMessage(content=PERSONAL)]])

    # These operations may remove personal values before the shared final boundary.

    assert payloads
    assert all(original not in str(payloads) for original in ORIGINALS)


def test_unsupported_image_stops_before_any_http_call():
    payloads = []
    message = HumanMessage(
        content=[{"type": "image_url", "image_url": {"url": PERSONAL}}]
    )
    with pytest.raises(LLMError, match="safely prepared"):
        invoke_llm(provider_with_transport(payloads), [message])
    assert payloads == []


def test_answer_retry_sends_the_same_masked_http_body():
    payloads = []
    provider = provider_with_transport(payloads, fail_first=True)
    invoke_llm_in_time(provider, [HumanMessage(content=PERSONAL)], lambda: 20)
    assert len(payloads) == 2
    assert payloads[0] == payloads[1]
    assert_masked(payloads)


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_retrieval_transport_and_trace_hook_do_not_export_raw_question(asynchronous):
    payloads = []

    def receive(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"results": []})

    settings = RagClientSettings(
        KNOWLEDGE_SERVICE_URL="https://synthetic.test",
        KNOWLEDGE_TOP_K=3,
        KNOWLEDGE_TIMEOUT_SECONDS=5,
    )
    transport = httpx.MockTransport(receive)
    client = KnowledgeRagClient(
        settings,
        http_client=httpx.Client(transport=transport, base_url=settings.base_url),
        async_http_client=httpx.AsyncClient(
            transport=transport, base_url=settings.base_url
        ),
    )
    if asynchronous:
        asyncio.run(client.aretrieve(PERSONAL))
    else:
        client.retrieve(PERSONAL)
    assert_masked(payloads)
    assert trace_inputs({"self": client, "question": PERSONAL}) == {
        "question_length": len(PERSONAL)
    }


def test_provider_errors_do_not_echo_unrecognized_text_or_codes(caplog):
    request = httpx2.Request("POST", "https://synthetic.test/chat/completions")
    error = openai.BadRequestError(
        PERSONAL,
        response=httpx2.Response(400, request=request),
        body={"code": PERSONAL, "message": PERSONAL},
    )
    for failure in (ValueError(PERSONAL), LLMRequestError(PERSONAL), error):
        cleaned = to_llm_error(failure)
        assert all(original not in str(cleaned) for original in ORIGINALS)
    assert all(original not in caplog.text for original in ORIGINALS)
