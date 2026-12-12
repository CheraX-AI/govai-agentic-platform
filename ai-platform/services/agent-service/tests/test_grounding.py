"""GA-222 synthetic evidence checks and intercepted SDK responses."""

import asyncio
import json
from datetime import date

import pytest
from helpers import SYNTHETIC_QUESTION
from test_pii_boundary import provider_with_transport
from test_relevance import SOURCE, make_scored_agent

from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.agents.knowledge_agent.grounding import validate_grounded_answer
from app.agents.orchestrator.constants import INSUFFICIENT_KNOWLEDGE_REPLY
from app.agents.orchestrator.workflow import build_graph
from app.api.main import build_reply
from app.api.schemas import ChatRequest
from app.api.streaming import astream_answer, stream_answer
from app.tools.knowledge_rag_client import KnowledgeServiceConfigError

# A fictional, reviewed passage. It is not legal or government guidance.

PASSAGE = "The synthetic fee is LKR 100. Applicants must bring synthetic form TF-1."
EVIDENCE = {
    **SOURCE,
    "text": PASSAGE,
    "verification_status": "reviewed",
    "document_date": "2026-01-01",
    "valid_until": "2099-01-01",
}
TODAY = date(2026, 12, 6)


def draft(text=PASSAGE, source_id=EVIDENCE["chunk_id"]):
    return json.dumps({"claims": [{"text": text, "source_ids": [source_id]}]})


def test_reference_metadata_is_built_from_the_retrieved_record_not_the_model():
    result = validate_grounded_answer(draft(), [EVIDENCE], TODAY)
    assert result.answer == PASSAGE + " [1]"
    assert result.sources[0].model_dump() == {
        "number": 1,
        "title": EVIDENCE["document_title"],
        "page": EVIDENCE["page_number"],
    }


@pytest.mark.parametrize(
    "raw",
    [
        "An uncited unsupported answer.",
        "{}",
        '{"claims": [], "actions": [{"url": "https://invalid.test"}]}',
        '{"claims": [], "claims": []}',
        draft(source_id="fabricated-document"),
        draft(
            "The synthetic fee is LKR 200. Applicants must bring synthetic form TF-1."
        ),
        draft("The deadline is 1 January 2027."),
        draft("Call 0112345678 for approval."),
        draft("You are eligible for the synthetic service."),
        draft("Applicants must bring synthetic form TF-1."),
        draft("[1] The fee is LKR 200."),
        "[1] " + PASSAGE,
        '{"claims": [{"text": "Synthetic", "source_ids": ["fake"], "verified": true}]}',
    ],
)
def test_unsupported_drafts_return_no_claim_or_source_metadata(raw):
    result = validate_grounded_answer(raw, [EVIDENCE], TODAY)
    assert result.answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert result.sources == []


@pytest.mark.parametrize(
    "changes",
    [
        {"publication_status": "draft"},
        {"document_id": None},
        {"document_title": None},
        {"page_number": None},
        {"page_number": 0},
        {"verification_status": None},
        {"verification_status": "unverified"},
        {"verification_status": "conflicting"},
        {"verification_status": "stale"},
        {"valid_until": "2026-01-01"},
        {"document_date": "2099-01-01"},
        {"document_date": "invalid"},
    ],
)
def test_missing_unreviewed_stale_or_invalid_evidence_falls_back(changes):
    result = validate_grounded_answer(draft(), [{**EVIDENCE, **changes}], TODAY)
    assert result.answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert result.sources == []


@pytest.mark.parametrize(
    "text",
    [
        "<script>synthetic()</script>",
        "[Continue](javascript:synthetic())",
        "[Form](https://invalid.test/form.pdf)",
        "Official site: https://invalid.test/",
        "mailto:synthetic@example.test",
        "tel:0112345678",
        "A forged reference [99].",
    ],
)
def test_even_copied_active_content_or_unresolved_destinations_are_not_exposed(text):
    result = validate_grounded_answer(draft(text), [{**EVIDENCE, "text": text}], TODAY)
    assert result.answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert result.sources == []


def test_substring_matching_cannot_drop_a_negation_or_condition():
    evidence = {
        **EVIDENCE,
        "text": "Applicants are not eligible unless approved by the test office.",
    }
    assert (
        validate_grounded_answer(
            draft("Applicants are eligible."), [evidence], TODAY
        ).sources
        == []
    )


def test_whitespace_normalization_does_not_require_changing_source_meaning():
    evidence = {**EVIDENCE, "text": PASSAGE.replace(" ", "\n")}
    assert validate_grounded_answer(draft(), [evidence], TODAY).sources


def test_conflicting_fee_passages_return_the_fixed_fallback():
    second = {
        **EVIDENCE,
        "chunk_id": "second:0",
        "text": "The synthetic fee is LKR 200.",
    }
    raw = json.dumps(
        {
            "claims": [
                {"text": PASSAGE, "source_ids": [EVIDENCE["chunk_id"]]},
                {"text": second["text"], "source_ids": [second["chunk_id"]]},
            ]
        }
    )
    assert validate_grounded_answer(raw, [EVIDENCE, second], TODAY).sources == []


def test_duplicate_chunk_identity_cannot_resolve_to_ambiguous_evidence():
    assert validate_grounded_answer(draft(), [EVIDENCE, EVIDENCE], TODAY).sources == []


def test_missing_document_date_is_explicitly_flagged():
    result = validate_grounded_answer(
        draft(), [{**EVIDENCE, "document_date": None}], TODAY
    )
    assert "Document date unavailable" in result.answer


# The SDK request/response path is real; its transport is fully intercepted.


@pytest.mark.parametrize("mode", ["plain", "stream", "async"])
@pytest.mark.parametrize("valid", [False, True])
def test_grounding_checks_run_before_any_provider_text_is_released(mode, valid):
    payloads = []
    raw = draft() if valid else draft("The synthetic fee is LKR 999.")
    agent, _, _ = make_scored_agent([EVIDENCE])
    agent = KnowledgeAgent(
        provider_with_transport(payloads, reply=raw),
        agent.rag_client,
        grounding_enabled=True,
    )
    published = []
    if mode == "async":
        answer = asyncio.run(
            agent.aanswer(SYNTHETIC_QUESTION, on_text=published.append)
        )
    else:
        answer = agent.answer(
            SYNTHETIC_QUESTION, on_text=published.append if mode == "stream" else None
        )
    expected = PASSAGE + " [1]" if valid else INSUFFICIENT_KNOWLEDGE_REPLY
    assert answer.answer == expected
    assert published == ([] if mode == "plain" else [expected])
    assert bool(answer.sources) is valid
    assert len(payloads) == 1
    assert "answer_contract" in payloads[0]["messages"][0]["content"]


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("structured", [False, True])
def test_public_stream_only_returns_server_built_citation_fields(
    asynchronous, structured
):
    passage = PASSAGE
    if structured:
        passage = "Follow these steps:\n1. File TF-1.\n2. Visit the test counter."
    agent, _, _ = make_scored_agent([{**EVIDENCE, "text": passage}])
    agent = KnowledgeAgent(
        provider_with_transport([], reply=draft(passage)),
        agent.rag_client,
        grounding_enabled=True,
    )
    graph = build_graph(agent)
    request = ChatRequest(message=SYNTHETIC_QUESTION)
    if asynchronous:

        async def collect():
            return [
                json.loads(frame)
                async for frame in astream_answer(graph, request, {}, structured)
            ]

        frames = asyncio.run(collect())
    else:
        frames = [
            json.loads(frame) for frame in stream_answer(graph, request, {}, structured)
        ]
    assert [frame["type"] for frame in frames] == ["text", "complete"]
    source = frames[-1]["reply"]["sources"][0]
    assert set(source) == {"number", "title", "page"}
    assert source["title"] == EVIDENCE["document_title"]
    if structured:
        assert frames[-1]["reply"]["blocks"][0]["type"] == "steps"
    assert set(frames[0]) == {"v", "type", "text"}


def test_plain_response_does_not_attach_citations_from_an_older_reply():
    from langchain_core.messages import AIMessage

    result = {
        "reply": AIMessage(content="Different synthetic reply."),
        "knowledge_answer": {
            "answer": PASSAGE,
            "sources": [{"number": 1, "title": "Synthetic", "page": 1}],
        },
    }
    assert build_reply(result, None, "synthetic-request").sources is None


def test_grounding_cannot_be_enabled_without_a_calibrated_retrieval_client():
    with pytest.raises(
        KnowledgeServiceConfigError, match="calibrated retrieval cutoff"
    ):
        KnowledgeAgent(None, None, grounding_enabled=True)


def test_plain_response_keeps_server_built_citations_for_the_matching_answer():
    from langchain_core.messages import AIMessage

    validated = validate_grounded_answer(draft(), [EVIDENCE], TODAY)
    result = {
        "reply": AIMessage(content=validated.answer),
        "knowledge_answer": validated.model_dump(),
    }
    reply = build_reply(result, None, "synthetic-request")
    assert reply.sources[0].title == EVIDENCE["document_title"]
    assert reply.answer == validated.answer


@pytest.mark.parametrize("mode", [None, "true", "false", "invalid"])
def test_factory_requires_explicit_grounding_activation_without_reading_real_settings(
    mode, monkeypatch
):
    from app.agents.knowledge_agent import agent as module

    synthetic, _, _ = make_scored_agent([EVIDENCE])
    monkeypatch.setattr(
        module, "create_rag_client", lambda **kwargs: synthetic.rag_client
    )
    monkeypatch.setattr(
        module, "load_llm_settings", lambda **kwargs: synthetic.provider.settings
    )
    monkeypatch.setattr(
        module, "create_llm_provider", lambda settings: synthetic.provider
    )
    if mode is None:
        monkeypatch.delenv("AGENT_GROUNDING_ENABLED", raising=False)
    else:
        monkeypatch.setenv("AGENT_GROUNDING_ENABLED", mode)
    if mode == "invalid":
        with pytest.raises(KnowledgeServiceConfigError, match="must be true or false"):
            module.create_knowledge_agent()
    else:
        assert module.create_knowledge_agent().grounding_enabled is (mode == "true")
