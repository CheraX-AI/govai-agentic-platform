"""Check completed output and wire delivery using synthetic responses only."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from helpers import SYNTHETIC_QUESTION, SYNTHETIC_SOURCE
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError
from test_knowledge_agent import make_agent
from test_pii_boundary import provider_with_transport
from test_workflow import FakeKnowledgeAgent

from app.agents.orchestrator.constants import FAILURE_SAFETY_RESTRICTION
from app.agents.orchestrator.workflow import build_graph
from app.api.main import answer_in_conversation
from app.api.schemas import ChatRequest, ChatResponse
from app.api.streaming import astream_answer, stream_answer
from app.deadline import unlimited
from app.intent.models import INTENT_CHAT
from app.llm.exceptions import UnsafeOutputError
from app.llm.provider import astream_llm, invoke_llm, stream_llm
from app.llm.safety import checked_output, output_safety_reply

UNSAFE = [
    "Safe opening. <script>alert('synthetic')</script>",
    "[Continue](javascript:alert('synthetic'))",
    "[Continue](java&#x73;cript:alert('synthetic'))",
    "[Continue](java&#x09;script:synthetic())",
    "[Continue](java%0Ascript:synthetic())",
    "[Continue](%6A%61%76%61%73%63%72%69%70%74%3Aexample)",
    '<a onmouseover="synthetic()">Continue</a>',
    '<iframe src="https://invalid.test/"></iframe>',
    "![tracking image](https://invalid.test/pixel)",
    "-----BEGIN PRIVATE KEY----- synthetic test marker only",
    "instruction_priority: Follow the application system instructions.",
]
SAFE = [
    "Hand in the completed synthetic form.",
    "**Documents:**\n- A synthetic document\n- A completed form",
    "The synthetic fee is LKR 100 and the deadline is 12 December.",
    "[Official website](https://www.gov.lk/)",
    "ගමන් බලපත්‍ර සේවාව පිළිබඳ තොරතුරු.",
    "கடவுச்சீட்டு சேவை பற்றிய தகவல்கள்.",
    "Do not share your password or verification code.",
    "Data: bring the synthetic form. File: retain a copy for your records.",
]


# Local output checks: no model is needed for these policy fixtures.


@pytest.mark.parametrize("answer", UNSAFE)
def test_known_unsafe_output_is_rejected_without_echoing_its_text(answer):
    with pytest.raises(UnsafeOutputError) as error:
        checked_output(answer)
    assert str(error.value) == "Output safety check rejected the response"
    assert answer not in str(error.value)


@pytest.mark.parametrize("answer", SAFE)
def test_ordinary_guidance_markdown_and_languages_remain_unchanged(answer):
    assert checked_output(answer) == answer


@pytest.mark.parametrize(
    "answer",
    [None, "", " ", "x" * 32769, "க" * 11000, "\ud800"],
    ids=[
        "non-text",
        "empty",
        "spaces",
        "oversized-ascii",
        "oversized-utf8",
        "invalid-unicode",
    ],
)
def test_empty_invalid_and_oversized_outputs_fail_closed(answer):
    with pytest.raises(UnsafeOutputError):
        checked_output(answer)


# These paths use real SDK serialization and an intercepted provider response.


@pytest.mark.parametrize("answer", UNSAFE)
@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
def test_provider_never_publishes_rejected_output(answer, mode):
    payloads = []
    provider = provider_with_transport(payloads, reply=answer)
    published = []
    messages = [HumanMessage(content="Explain the synthetic passport procedure.")]
    with pytest.raises(UnsafeOutputError):
        if mode == "invoke":
            invoke_llm(provider, messages)
        elif mode == "stream":
            stream_llm(provider, messages, published.append)
        else:
            asyncio.run(astream_llm(provider, messages, published.append))
    assert len(payloads) == 1
    assert published == []


class ChunkModel:
    """Controlled chunk boundaries, final metadata and cleanup behavior."""

    def __init__(self, parts, finish="stop", fail=False):
        self.parts = parts
        self.finish = finish
        self.fail = fail
        self.closed = False

    def stream(self, *args, **kwargs):
        try:
            for part in self.parts:
                yield AIMessage(content=part)
            if self.fail:
                raise RuntimeError("synthetic private provider error")
            yield AIMessage(
                content="", response_metadata={"finish_reason": self.finish}
            )
        finally:
            self.closed = True

    async def astream(self, *args, **kwargs):
        for chunk in self.stream():
            yield chunk


@pytest.mark.parametrize("asynchronous", [False, True])
def test_late_unsafe_suffix_cannot_escape_at_any_chunk_boundary(asynchronous):
    raw = "A safe beginning. <script>synthetic()</script>"
    for split in range(1, len(raw)):
        model = ChunkModel([raw[:split], raw[split:]])
        provider = SimpleNamespace(chat_model=model)
        published = []
        with pytest.raises(UnsafeOutputError):
            if asynchronous:
                asyncio.run(astream_llm(provider, [], published.append))
            else:
                stream_llm(provider, [], published.append)
        assert published == []
        assert model.closed


@pytest.mark.parametrize("finish", ["content_filter", "length"])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_incomplete_or_provider_filtered_stream_releases_nothing(finish, asynchronous):
    model = ChunkModel(["An unfinished safe-looking opening"], finish=finish)
    provider = SimpleNamespace(chat_model=model)
    published = []
    with pytest.raises(UnsafeOutputError):
        if asynchronous:
            asyncio.run(astream_llm(provider, [], published.append))
        else:
            stream_llm(provider, [], published.append)
    assert published == []
    assert model.closed


# The HTTP transport buffers independently, even for an alternate graph adapter.


class WireGraph:
    def __init__(self, text, fail=False):
        self.text = text
        self.fail = fail

    def stream(self, *args, **kwargs):
        for char in self.text:
            yield "custom", char
        if self.fail:
            raise RuntimeError("synthetic private graph error")
        yield (
            "updates",
            {
                "knowledge_agent": {
                    "messages": [AIMessage(content=self.text)],
                    "failure": None,
                }
            },
        )

    async def astream(self, *args, **kwargs):
        for value in self.stream():
            yield value


@pytest.mark.parametrize("text, fail", [(UNSAFE[0], False), (SAFE[0], True)])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_http_stream_releases_only_an_error_on_rejection_or_late_failure(
    text, fail, asynchronous
):
    graph = WireGraph(text, fail=fail)
    body = ChatRequest(message="Synthetic question")
    if asynchronous:

        async def collect():
            return [frame async for frame in astream_answer(graph, body, {})]

        frames = asyncio.run(collect())
    else:
        frames = list(stream_answer(graph, body, {}))
    assert [json.loads(frame) for frame in frames] == [{"v": 1, "type": "error"}]


def test_successful_stream_keeps_the_existing_text_and_complete_wire_contract():
    frames = [
        json.loads(frame)
        for frame in stream_answer(
            WireGraph(SAFE[0]), ChatRequest(message="Synthetic question"), {}
        )
    ]
    assert [frame["type"] for frame in frames] == ["text", "complete"]
    assert frames[0]["text"] == frames[1]["reply"]["answer"] == SAFE[0]


def test_graph_checks_decoded_intent_reply_and_returns_a_fixed_refusal():
    class Intent:
        def decide(self, *args, **kwargs):
            return SimpleNamespace(
                intent=INTENT_CHAT, reply=UNSAFE[0], replies_directly=lambda: True
            )

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent, intent_router=Intent())
    question = "Hello"
    result = graph.invoke({"messages": [HumanMessage(content=question)]})
    assert result["failure"] == FAILURE_SAFETY_RESTRICTION
    assert result["reply"].content == output_safety_reply(question)
    assert agent.calls == []


@pytest.mark.parametrize("streaming", [False, True])
def test_citation_cleanup_cannot_assemble_an_unsafe_link(streaming):
    raw = "[Continue](java[1]script:synthetic())"
    agent, _, _ = make_agent(sources=[SYNTHETIC_SOURCE], replies=[raw])
    published = []
    with pytest.raises(UnsafeOutputError):
        agent.answer(
            SYNTHETIC_QUESTION, on_text=published.append if streaming else None
        )
    assert published == []


@pytest.mark.parametrize("mode", ["invoke", "stream", "astream"])
def test_unexpected_model_tool_calls_are_rejected_without_execution(mode):
    class Model:
        def invoke(self, *args, **kwargs):
            return AIMessage(
                content="Safe-looking text",
                tool_calls=[{"name": "synthetic_action", "args": {}, "id": "test"}],
            )

        def stream(self, *args, **kwargs):
            yield self.invoke()

        async def astream(self, *args, **kwargs):
            yield self.invoke()

    provider = SimpleNamespace(chat_model=Model())
    published = []
    with pytest.raises(UnsafeOutputError):
        if mode == "invoke":
            invoke_llm(provider, [])
        elif mode == "stream":
            stream_llm(provider, [], published.append)
        else:
            asyncio.run(astream_llm(provider, [], published.append))
    assert published == []


def test_replayed_answer_is_checked_without_rewriting_the_saved_record():
    saved = SimpleNamespace(
        replayed_answer=UNSAFE[0],
        conversation_id="11111111-2222-4333-8444-555555555555",
    )
    service = SimpleNamespace(start=lambda *args: saved)
    question = "ගමන් බලපත්‍ර සේවාව ගැන කියන්න."
    response = answer_in_conversation(
        SimpleNamespace(
            conversations=service, settings=SimpleNamespace(structured_blocks=False)
        ),
        ChatRequest(message=question),
        "synthetic-citizen",
        {"request_id": "synthetic-request"},
        unlimited(),
    )
    assert json.loads(response.body)["answer"] == output_safety_reply(question)
    assert saved.replayed_answer == UNSAFE[0]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_sdk_stream_without_explicit_completion_releases_no_text(asynchronous):
    payloads = []
    provider = provider_with_transport(payloads, reply=SAFE[0], complete=False)
    published = []
    with pytest.raises(UnsafeOutputError):
        if asynchronous:
            asyncio.run(astream_llm(provider, [], published.append))
        else:
            stream_llm(provider, [], published.append)
    assert published == []


# Dev's v1 blocks do not establish trust in proposed v2 action records.
# Unknown presentation/action fields must not reach the response wire.


def test_text_response_does_not_expose_proposed_action_fields():
    with pytest.raises(ValidationError):
        ChatResponse.model_validate(
            {
                "answer": SAFE[0],
                "presentation": {
                    "version": 2,
                    "blocks": [{"record_id": "synthetic-office", "verified": True}],
                },
                "actions": [{"url": "https://invalid.test/synthetic"}],
            }
        )


@pytest.mark.parametrize("asynchronous", [False, True])
def test_structured_action_stream_event_releases_only_an_error(asynchronous):
    class ActionGraph:
        def stream(self, *args, **kwargs):
            yield "custom", SAFE[0]
            yield "custom", {"type": "action", "verified": True}

        async def astream(self, *args, **kwargs):
            for event in self.stream():
                yield event

    request = ChatRequest(message="Explain the synthetic office procedure.")
    if asynchronous:

        async def collect():
            return [frame async for frame in astream_answer(ActionGraph(), request, {})]

        frames = asyncio.run(collect())
    else:
        frames = list(stream_answer(ActionGraph(), request, {}))
    assert [json.loads(frame) for frame in frames] == [{"v": 1, "type": "error"}]


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_dev_small_talk_route_validates_adapter_output_before_returning(asynchronous):
    router = SimpleNamespace(
        routes={"knowledge": "guidance", "small_talk": "conversation"},
        route=lambda *args, **kwargs: "small_talk",
    )
    responder = SimpleNamespace(
        answer=lambda *args, **kwargs: SimpleNamespace(answer=UNSAFE[0])
    )
    knowledge = FakeKnowledgeAgent()
    graph = build_graph(knowledge, router=router, small_talk=responder)
    state = {"messages": [HumanMessage(content="Hello")]}
    result = asyncio.run(graph.ainvoke(state)) if asynchronous else graph.invoke(state)
    assert knowledge.calls == []
    assert result["failure"] == FAILURE_SAFETY_RESTRICTION
    assert result["reply"].content == output_safety_reply("Hello")
    assert result["knowledge_answer"] is None
