"""Inspect real SDK HTTP bodies without contacting external AI services."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import httpx2
import openai
import pytest
from helpers import make_settings
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agents.knowledge_agent.prompts import build_rag_messages
from app.agents.knowledge_agent.rewrite import rewrite_query
from app.agents.orchestrator.constants import ROUTE_APPLICATION
from app.agents.orchestrator.prompts import (
    APPLICATION_ROUTE_DESCRIPTION,
    ROUTE_DESCRIPTIONS,
)
from app.agents.orchestrator.router import Router
from app.agents.orchestrator.small_talk import SmallTalkResponder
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


def test_dev_application_router_keeps_pending_fields_and_masks_outgoing_context():
    payloads = []
    provider = provider_with_transport(payloads, reply=ROUTE_APPLICATION)
    routes = {**ROUTE_DESCRIPTIONS, ROUTE_APPLICATION: APPLICATION_ROUTE_DESCRIPTION}
    router = Router(provider, routes)

    # Continue the pending application using only its field names in the router
    # prompt. The actual SDK payload must still mask questions and prior turns.

    route = router.route(
        PERSONAL,
        history=[HumanMessage(content=PERSONAL)],
        pending_fields=["phone_number"],
    )
    assert route == ROUTE_APPLICATION
    assert len(payloads) == 1
    assert "phone_number" in json.dumps(payloads)
    assert_masked(payloads)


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


@pytest.mark.parametrize("operation", ["router", "small-talk", "rewrite"])
@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda case: case["id"])
def test_dev_orchestrator_calls_use_masked_actual_provider_payloads(operation, case):
    payloads = []
    provider = provider_with_transport(payloads, reply="knowledge")
    question = case["text"]
    history = [
        HumanMessage(content=question),
        AIMessage(content="Earlier: " + question),
    ]

    # All three new Dev paths reach the same real SDK boundary. Only its HTTP
    # transport is stubbed; no endpoint, credentials or live model is contacted.

    if operation == "router":
        Router(provider, ROUTE_DESCRIPTIONS).route(question, history=history)
    elif operation == "small-talk":
        SmallTalkResponder(provider).answer(question, history=history)
    else:
        rewrite_query(provider, question, history)
    assert payloads
    wire = json.dumps(payloads, ensure_ascii=False)
    assert all(value not in wire for value in case["originals"])
    assert all(value in wire for value in case["placeholders"])
    if not case["originals"]:
        assert question in wire
    assert history[0].content == question


def test_api_graph_factory_preserves_dev_routing_and_masked_requests(monkeypatch):
    from app.agents.orchestrator import workflow
    from app.api import main

    payloads = []
    provider = provider_with_transport(payloads, reply="small_talk")

    def unexpected_knowledge_call(*args, **kwargs):
        pytest.fail("A small-talk route reached the Knowledge Agent")

    monkeypatch.setattr(workflow, "load_llm_provider", lambda: provider)
    monkeypatch.setattr(
        workflow,
        "create_knowledge_agent",
        lambda: SimpleNamespace(answer=unexpected_knowledge_call),
    )
    monkeypatch.setattr(main, "load_memory_settings", lambda: None)
    monkeypatch.setattr(main, "load_mcp_settings", lambda: None)

    # Exercise the actual startup graph factory, router and small-talk responder,
    # without reading process configuration or creating a database/model connection.

    graph, memory_graph, conversations, checkpointer, tools_factory = (
        main.build_graphs()
    )
    assert (memory_graph, conversations, checkpointer, tools_factory) == (
        None,
        None,
        None,
        None,
    )
    result = graph.invoke({"messages": [HumanMessage(content="Hello " + PERSONAL)]})
    assert result["route"] == "small_talk"
    assert result["reply"].content == "small_talk"
    assert len(payloads) == 2
    assert_masked(payloads)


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


@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
@pytest.mark.parametrize("purpose", ["document_extraction", "application_filling"])
def test_claimed_local_purpose_cannot_bypass_external_masking(mode, purpose):
    payloads = []
    provider = provider_with_transport(payloads)
    callback = CaptureLabels()
    messages = [
        HumanMessage(content="Keep the original values for my application: " + PERSONAL)
    ]
    config = {
        "metadata": {
            "purpose": purpose,
            "provider_location": "local",
            "allow_personal_data": True,
            "masking_enabled": False,
            "confirmed_fields": PERSONAL,
        },
        "callbacks": [callback],
    }

    # A prompt or metadata claim is not permission to send original citizen data.
    # The current provider is external in every invocation mode.

    if mode == "invoke":
        invoke_llm(provider, messages, config=config)
    elif mode == "stream":
        stream_llm(provider, messages, lambda text: None, config=config)
    else:
        asyncio.run(astream_llm(provider, messages, lambda text: None, config=config))
    assert_masked(payloads)
    assert callback.labels is not None
    assert all(value not in str(callback.labels) for value in ORIGINALS)

    # Outbound masking copies data; it must not destroy the protected source
    # that an authorized document or profile workflow may need later.

    assert messages[0].content.endswith(PERSONAL)
    assert config["metadata"]["confirmed_fields"] == PERSONAL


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


@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
def test_unsupported_image_stops_before_any_http_call(mode):
    payloads = []
    message = HumanMessage(
        content=[{"type": "image_url", "image_url": {"url": PERSONAL}}]
    )
    with pytest.raises(LLMError, match="safely prepared"):
        provider = provider_with_transport(payloads)
        if mode == "invoke":
            invoke_llm(provider, [message])
        elif mode == "stream":
            stream_llm(provider, [message], lambda text: None)
        else:
            asyncio.run(astream_llm(provider, [message], lambda text: None))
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
