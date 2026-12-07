"""Synthetic streaming tests; no Azure OpenAI, retrieval server or private data."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from helpers import SYNTHETIC_SOURCE
from langchain_core.messages import AIMessage

from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.api.config import AgentAPISettings
from app.api.main import CHAT_PATH, create_app
from app.api.schemas import ChatRequest
from app.api.streaming import STREAM_MEDIA, stream_answer
from app.graph.workflow import build_graph
from app.llm.provider import stream_llm

AUTH = {
    "Authorization": "Bearer synthetic-service-token-0123456789abcdef",
    "X-GovAI-Citizen": "synthetic-citizen",
}


def make_client(graph):
    return TestClient(
        create_app(
            graph=graph,
            settings=AgentAPISettings(
                auth_mode="bearer", token="synthetic-service-token-0123456789abcdef"
            ),
        )
    )


class StreamingGraph:
    def __init__(self, fail=False):
        self.fail = fail

    def stream(self, state, config, stream_mode):
        assert config["configurable"]["govai_stream"]
        assert stream_mode == ["custom", "updates"]
        yield "custom", "Synthetic "
        if self.fail:
            raise RuntimeError("private failure")
        yield "custom", "answer"
        yield (
            "updates",
            {
                "knowledge_agent": {
                    "messages": [AIMessage(content="Synthetic answer")],
                    "failure": None,
                }
            },
        )

    async def astream(self, state, config, stream_mode):
        for item in self.stream(state, config, stream_mode):
            yield item


def test_api_stream_and_service_auth():
    with make_client(StreamingGraph()) as client:
        assert (
            client.post(
                CHAT_PATH,
                json={"message": "Synthetic question"},
                headers={"Accept": STREAM_MEDIA},
            ).status_code
            == 401
        )
        result = client.post(
            CHAT_PATH,
            json={"message": "Synthetic question"},
            headers={**AUTH, "Accept": STREAM_MEDIA},
        )
        frames = [json.loads(line) for line in result.text.splitlines()]
        assert [f["type"] for f in frames] == ["text", "complete"]
        assert result.headers["x-accel-buffering"] == "no"
        assert frames[-1]["reply"]["answer"] == "Synthetic answer"


def test_disconnect_is_never_complete():
    frames = list(
        stream_answer(
            StreamingGraph(True), ChatRequest(message="Synthetic question"), {}
        )
    )
    assert json.loads(frames[-1])["type"] == "error"
    assert "private failure" not in "".join(frames)


def test_real_graph_custom_stream_mode():
    class Agent:
        def answer(
            self,
            question,
            request_id=None,
            history=(),
            context=None,
            deadline=None,
            search_query=None,
            on_text=None,
        ):
            on_text("Synthetic ")
            on_text("answer")
            return KnowledgeAnswer(
                answer="Synthetic answer", scope="govai_documents", prompt_version="v2"
            )

    frames = [
        json.loads(line)
        for line in stream_answer(
            build_graph(Agent()), ChatRequest(message="Synthetic question"), {}
        )
    ]
    assert [f["type"] for f in frames] == ["text", "complete"]


@pytest.mark.parametrize(
    "raw",
    [
        " One [1] answer ",
        "One [1, 2] answer",
        "English [2] example €",
        "One [",
        "One [12",
        "One [abc",
        "A" * 4000,
    ],
)
def test_citation_policy_preserved_at_every_chunk_boundary(monkeypatch, raw):
    from app.agents.knowledge_agent import agent as module
    from app.agents.knowledge_agent.prompts import AVAILABLE_DOCUMENTS_SCOPE

    monkeypatch.setattr(module, "build_rag_messages", lambda *args: [])

    def fake_stream(provider, messages, callback, config=None):
        for end in range(1, len(raw) + 1):
            callback(raw[:end])
        return raw.strip()

    monkeypatch.setattr(module, "stream_llm", fake_stream)
    rag = SimpleNamespace(retrieve=lambda *args, **kwargs: [SYNTHETIC_SOURCE])
    agent = KnowledgeAgent(None, rag, AVAILABLE_DOCUMENTS_SCOPE)
    chunks = []
    result = agent.answer("Synthetic question", on_text=chunks.append)
    assert "".join(chunks) == result.answer == module.remove_citations(raw)
    assert len(chunks) < 2048


def test_provider_stream_closes_and_bounds():
    class Model:
        def stream(self, messages, config=None):
            yield SimpleNamespace(text="Synthetic ")
            yield SimpleNamespace(text="answer")

    out = []
    assert (
        stream_llm(SimpleNamespace(chat_model=Model()), [], out.append)
        == "Synthetic answer"
    )
    assert out == ["Synthetic answer"]


def test_invalid_question_retains_existing_advice_response():
    from app.agents.knowledge_agent.validation import InvalidQuestionError

    class Agent:
        def answer(
            self,
            question,
            request_id=None,
            history=(),
            context=None,
            deadline=None,
            search_query=None,
            on_text=None,
        ):
            raise InvalidQuestionError("Synthetic advice on how to ask")

    frames = [
        json.loads(line)
        for line in stream_answer(build_graph(Agent()), ChatRequest(message="x"), {})
    ]
    assert frames[-1]["type"] == "complete"
    assert frames[-1]["reply"]["answer"] == "Synthetic advice on how to ask"
