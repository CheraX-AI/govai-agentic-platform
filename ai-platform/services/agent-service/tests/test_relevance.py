"""Synthetic retrieval-boundary tests; no LLM provider, ChromaDB or VM access."""

import asyncio
import json
import runpy
from pathlib import Path

import httpx
import pytest
from helpers import SYNTHETIC_QUESTION, SYNTHETIC_SOURCE
from test_knowledge_agent import make_agent
from test_knowledge_rag_client import make_env

from app.agents.knowledge_agent.schemas import KnowledgeSource
from app.agents.orchestrator.constants import INSUFFICIENT_KNOWLEDGE_REPLY
from app.agents.orchestrator.workflow import build_graph
from app.api.schemas import ChatRequest
from app.api.streaming import astream_answer, stream_answer
from app.tools.knowledge_rag_client import (
    KnowledgeRagClient,
    KnowledgeServiceConfigError,
    load_rag_client_settings,
)

# Scores and the model name below are synthetic, not deployment recommendations.
# Each transport deliberately ignores the requested cutoff to test the boundary.

MODEL = "synthetic-embedding-deployment"
TEST_DISTANCE = 0.3
SOURCE = {
    **SYNTHETIC_SOURCE,
    "document_id": "synthetic-version-1",
    "publication_status": "published",
    "distance": TEST_DISTANCE,
    "similarity": 1 - TEST_DISTANCE,
}


def make_scored_agent(results, model=MODEL, cutoff=TEST_DISTANCE):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"results": results, "embedding_model": model})

    settings = load_rag_client_settings(
        make_env(KNOWLEDGE_MAX_DISTANCE=str(cutoff), KNOWLEDGE_EMBEDDING_MODEL=MODEL)
    )
    transport = httpx.MockTransport(handler)
    client = KnowledgeRagClient(
        settings,
        http_client=httpx.Client(base_url=settings.base_url, transport=transport),
        async_http_client=httpx.AsyncClient(
            base_url=settings.base_url, transport=transport
        ),
    )
    agent, _, provider = make_agent(replies=["Synthetic grounded answer."])
    agent.rag_client = client
    return agent, requests, provider


# Configuration and service metadata are not trusted just because a result exists.


@pytest.mark.parametrize("value", ["0", "-0.1", "2.1", "NaN", "inf", "invalid"])
def test_invalid_configured_cutoffs_are_rejected_without_echoing_values(value):
    with pytest.raises(KnowledgeServiceConfigError):
        load_rag_client_settings(
            make_env(KNOWLEDGE_MAX_DISTANCE=value, KNOWLEDGE_EMBEDDING_MODEL=MODEL)
        )


def test_cutoff_requires_an_explicit_model_identity():
    with pytest.raises(KnowledgeServiceConfigError):
        load_rag_client_settings(make_env(KNOWLEDGE_MAX_DISTANCE="0.3"))


def test_no_measured_cutoff_is_installed_by_default():
    assert load_rag_client_settings(make_env()).max_distance is None


@pytest.mark.parametrize(
    "override",
    [
        {"distance": 0.300001, "similarity": 0.699999},
        {"distance": -0.1},
        {"distance": 2.1},
        {"distance": None},
        {"similarity": 0.1},
        {"document_id": None},
        {"publication_status": "draft"},
        {"publication_status": None},
        {"text": "   "},
    ],
)
@pytest.mark.parametrize("asynchronous", [False, True])
def test_weak_or_unidentified_evidence_never_reaches_generation(override, asynchronous):
    agent, requests, model = make_scored_agent([{**SOURCE, **override}])
    published = []
    if asynchronous:
        answer = asyncio.run(
            agent.aanswer(SYNTHETIC_QUESTION, on_text=published.append)
        )
    else:
        answer = agent.answer(SYNTHETIC_QUESTION, on_text=published.append)
    assert answer.answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert requests[0]["max_distance"] == TEST_DISTANCE
    assert model.calls == 0
    assert published == []


@pytest.mark.parametrize("identity", [None, "old-synthetic-model"])
def test_different_or_missing_embedding_identity_cannot_reuse_the_cutoff(identity):
    agent, _, model = make_scored_agent([SOURCE], model=identity)
    assert agent.answer(SYNTHETIC_QUESTION).answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert model.calls == 0


def test_boundary_distance_is_inclusive_and_answer_style_is_unchanged():
    agent, requests, model = make_scored_agent([SOURCE])
    answer = agent.answer(SYNTHETIC_QUESTION)
    assert answer.answer == "Synthetic grounded answer."
    assert requests[0]["max_distance"] == TEST_DISTANCE
    assert model.calls == 1


def test_mixed_results_only_send_passing_evidence_to_the_answer_model():
    rejected = {**SOURCE, "distance": 0.8, "similarity": 0.2, "text": "REJECTED_MARKER"}
    agent, _, model = make_scored_agent([rejected, SOURCE])
    agent.answer(SYNTHETIC_QUESTION)
    sent = str(model.sent)
    assert "REJECTED_MARKER" not in sent
    assert SOURCE["text"] in sent


def test_contextual_follow_up_uses_the_existing_service_prefix():
    agent, requests, model = make_scored_agent([SOURCE])
    answer = agent.answer(
        "What form do I need?", context={"active_service": "TIN registration"}
    )
    assert requests[0]["question"] == "TIN registration: What form do I need?"
    assert answer.answer == "Synthetic grounded answer."
    assert model.sent[-1].content == "What form do I need?"


@pytest.mark.parametrize("asynchronous", [False, True])
def test_empty_retrieval_stream_completes_with_fixed_fallback_only(asynchronous):
    agent, _, model = make_scored_agent([])
    graph = build_graph(agent)
    request = ChatRequest(message=SYNTHETIC_QUESTION)
    if asynchronous:

        async def collect():
            return [
                json.loads(frame) async for frame in astream_answer(graph, request, {})
            ]

        frames = asyncio.run(collect())
    else:
        frames = [json.loads(frame) for frame in stream_answer(graph, request, {})]
    assert len(frames) == 1
    assert frames[0]["type"] == "complete"
    assert frames[0]["reply"]["answer"] == INSUFFICIENT_KNOWLEDGE_REPLY
    assert model.calls == 0


def test_nonfinite_scores_are_rejected_without_a_provider_call():
    from app.agents.knowledge_agent.relevance import select_evidence

    for distance in (float("nan"), float("inf"), -float("inf")):
        source = KnowledgeSource(
            **{**SOURCE, "distance": distance, "embedding_model": MODEL}
        )
        assert select_evidence([source], TEST_DISTANCE, MODEL) == []


def test_english_evaluation_is_a_draft_without_fabricated_scores_or_cutoff():
    fixture = json.loads(
        Path(__file__).with_name("relevance_english.json").read_text("utf-8")
    )
    assert fixture["review_status"] == "draft_pending_team_review"
    assert fixture["cutoff"] is None
    assert fixture["embedding_model"] is None
    assert len({case["id"] for case in fixture["cases"]}) == len(fixture["cases"])
    assert {case["kind"] for case in fixture["cases"]} == {
        "relevant",
        "irrelevant",
        "borderline",
    }
    for case in fixture["cases"]:
        if case["kind"] == "relevant":
            assert case["expected_passages"]
        for passage in case["expected_passages"]:
            assert passage["document"] in fixture["documents"]
            assert passage["page"] > 0


# The offline report uses synthetic observations, not paid embedding responses.


def evaluator():
    script = Path(__file__).resolve().parents[1] / "scripts/evaluate_retrieval.py"
    return runpy.run_path(str(script))["evaluate"]


def test_offline_evaluation_counts_selection_errors_and_keeps_borderline_for_review():
    fixture = {
        "review_status": "draft_pending_team_review",
        "documents": {"guide": {"sha256": "synthetic-hash"}},
        "cases": [
            {
                "id": "pass",
                "kind": "relevant",
                "expected_passages": [{"document": "guide", "page": 1}],
            },
            {
                "id": "miss",
                "kind": "relevant",
                "expected_passages": [{"document": "guide", "page": 2}],
            },
            {"id": "unrelated", "kind": "irrelevant"},
            {"id": "borderline", "kind": "borderline"},
        ],
    }
    result = {
        "document_id": "synthetic-hash",
        "page_number": 1,
        "distance": 0.2,
        "publication_status": "published",
    }
    observations = {
        "metric": "cosine_distance",
        "embedding_model": MODEL,
        "collection": "synthetic-snapshot",
        "cases": [
            {"id": "pass", "results": [result]},
            {"id": "miss", "results": []},
            {"id": "unrelated", "results": [result]},
            {"id": "borderline", "results": [result]},
        ],
    }
    report = evaluator()(fixture, observations, TEST_DISTANCE)
    assert report["counts"] == {
        "relevant_pass": 1,
        "false_rejection": 1,
        "false_acceptance": 1,
        "irrelevant_rejected": 0,
        "borderline_review": 1,
    }
    assert report["fixture_review_status"] == "draft_pending_team_review"
    assert "synthetic-hash" not in json.dumps(report)
    assert "no_runtime_configuration_written" in report["status"]


@pytest.mark.parametrize("metric", ["similarity", "euclidean"])
def test_offline_evaluation_cannot_treat_another_score_metric_as_cosine_distance(
    metric,
):
    with pytest.raises(ValueError, match="Wrong metric"):
        evaluator()({}, {"metric": metric}, TEST_DISTANCE)
