"""Saved citation ownership, encryption and API replay using synthetic records."""

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from test_api import AUTH, CHAT_PATH, OTHER_CITIZEN, QUESTION, MemorySetup
from test_grounding import EVIDENCE, TODAY, draft

from app.agents.knowledge_agent.grounding import validate_grounded_answer
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.conversations.citations import (
    CitationBundle,
    check_citation_bundle,
    make_citation_bundle,
    saved_sources,
)
from app.conversations.store import ConversationStore
from app.memory.encryption import KeyRing, field_aad

# Fixed test key and identifiers; never use real account or deployment data.

RING = KeyRing(1, {1: b"c" * 32})
CONVERSATION = "11111111-2222-4333-8444-555555555555"
TURN = "11111111-2222-4333-8444-666666666666"


def grounded():
    result = validate_grounded_answer(draft(), [EVIDENCE], TODAY)
    return result, make_citation_bundle(result.answer, result.provenance)


def test_bundle_is_bounded_versioned_and_contains_no_full_passages():
    result, bundle = grounded()
    assert bundle.version == 1
    assert bundle.references[0].source_id == EVIDENCE["chunk_id"]
    assert bundle.references[0].document_id == EVIDENCE["document_id"]
    assert EVIDENCE["text"] not in bundle.model_dump_json()
    assert check_citation_bundle(result.answer, bundle) == bundle
    assert CitationBundle.model_validate_json(bundle.model_dump_json()) == bundle


def test_changed_answer_cannot_reuse_a_saved_citation_snapshot():
    _, bundle = grounded()
    with pytest.raises(ValueError, match="does not match"):
        check_citation_bundle("A different synthetic answer.", bundle)
    assert saved_sources("A different synthetic answer.", bundle) is None


def test_saved_references_are_labelled_as_historical_not_current_verification():
    result, bundle = grounded()
    references = saved_sources(result.answer, bundle)
    assert references[0].title.startswith("Saved reference (not reverified): ")
    assert set(references[0].model_dump()) == {"number", "title", "page"}
    assert saved_sources(result.answer, None) is None


def test_historical_label_keeps_multibyte_titles_within_the_existing_api_byte_limit():
    result, bundle = grounded()
    reference = bundle.references[0].model_copy(update={"title": "界" * 165})
    saved = make_citation_bundle(result.answer, [reference])
    title = saved_sources(result.answer, saved)[0].title
    assert title.startswith("Saved reference (not reverified): ")
    assert len(title.encode("utf-8")) <= 512
    assert "\ufffd" not in title


def test_public_source_title_cannot_exceed_the_backend_utf8_byte_limit():
    from pydantic import ValidationError

    from app.agents.knowledge_agent.schemas import AnswerSource

    with pytest.raises(ValidationError):
        AnswerSource(number=1, title="界" * 200, page=1)


class RecordingConnection:
    def __init__(self, rowcount=1):
        self.calls = []
        self.rowcount = rowcount

    @contextmanager
    def transaction(self):
        yield

    def execute(self, query, params):
        self.calls.append((query, params))
        return SimpleNamespace(rowcount=self.rowcount)


class RecordingPool:
    def __init__(self):
        self.connection_record = RecordingConnection()

    @contextmanager
    def connection(self):
        yield self.connection_record


def test_answer_and_encrypted_citations_are_saved_in_the_same_guarded_update():
    result, bundle = grounded()
    pool = RecordingPool()
    store = ConversationStore(pool, RING)
    store.complete_turn(
        CONVERSATION, TURN, result.answer, attempt=3, citation_bundle=bundle
    )
    query, params = pool.connection_record.calls[0]
    assert "answer_ciphertext = %s" in query and "citations_ciphertext = %s" in query
    assert "status = 'pending'" in query and "attempt = %s" in query
    assert params[-1] == 3
    assert result.answer.encode() not in params[0]
    assert EVIDENCE["document_title"].encode() not in params[2]
    assert store.open_citations(params[2], CONVERSATION, TURN, result.answer) == bundle


@pytest.mark.parametrize("mismatch", ["turn", "conversation", "answer", "bytes"])
def test_ciphertext_or_answer_swaps_do_not_restore_citations(mismatch):
    result, bundle = grounded()
    sealed = RING.seal_text(
        bundle.model_dump_json(), field_aad(CONVERSATION, TURN, "citations")
    )
    conversation, turn, answer = CONVERSATION, TURN, result.answer
    if mismatch == "turn":
        turn = "different-turn"
    elif mismatch == "conversation":
        conversation = "different-conversation"
    elif mismatch == "answer":
        answer = "Different answer."
    else:
        sealed = sealed[:-1] + bytes([sealed[-1] ^ 1])
    assert (
        ConversationStore(None, RING).open_citations(sealed, conversation, turn, answer)
        is None
    )


def test_corrupt_citation_metadata_does_not_discard_a_readable_history_turn():
    result, _ = grounded()
    row = {
        "seq": 1,
        "turn_id": TURN,
        "question_ciphertext": RING.seal_text(
            QUESTION, field_aad(CONVERSATION, TURN, "question")
        ),
        "answer_ciphertext": RING.seal_text(
            result.answer, field_aad(CONVERSATION, TURN, "answer")
        ),
        "citations_ciphertext": b"corrupt",
        "created_at": datetime.now(UTC),
        "answered_at": datetime.now(UTC),
    }
    turn = ConversationStore(None, RING).open_turns(CONVERSATION, [row])[0]
    assert turn.answer == result.answer
    assert turn.citation_bundle is None


class CitedAgent:
    def __init__(self, structured=False):
        self.calls = 0
        self.structured = structured

    def answer(self, question, **kwargs):
        self.calls += 1
        result, _ = grounded()
        if self.structured:
            passage = "Follow these steps:\n1. File TF-1.\n2. Visit the test counter."
            result = validate_grounded_answer(
                draft(passage), [{**EVIDENCE, "text": passage}], TODAY
            )
        return KnowledgeAnswer(
            answer=result.answer,
            sources=result.sources,
            provenance=result.provenance,
            scope="govai_documents",
            prompt_version="synthetic",
        )


@pytest.mark.parametrize("structured", [False, True])
def test_new_answer_retry_and_history_preserve_citations_without_rerunning_generation(
    structured,
):
    agent = CitedAgent(structured)
    setup = MemorySetup(agent=agent)
    with setup.client as client:
        client.app.state.settings = client.app.state.settings.model_copy(
            update={"structured_blocks": structured}
        )
        first = client.post(CHAT_PATH, json={"message": QUESTION}, headers=AUTH)
        assert first.status_code == 200
        body = first.json()
        conversation_id = body["conversation_id"]
        replay = client.post(
            CHAT_PATH,
            json={"message": QUESTION, "conversation_id": conversation_id},
            headers=AUTH,
        )
        assert replay.status_code == 200
        assert replay.json()["answer"] == body["answer"]
        assert replay.json()["sources"][0]["title"].startswith(
            "Saved reference (not reverified):"
        )
        assert agent.calls == 1
        path = f"/api/v1/conversations/{conversation_id}/turns"
        history = client.get(path, headers=AUTH)
        assert history.status_code == 200
        assert history.json()["turns"][0]["sources"] == replay.json()["sources"]
        if structured:
            assert body["blocks"][0]["type"] == "steps"
            assert replay.json()["blocks"] == body["blocks"]
            assert history.json()["turns"][0]["blocks"] == body["blocks"]
        for private in (
            "provenance",
            "citation_bundle",
            "document_id",
            "passage_sha256",
        ):
            assert private not in history.text
        other = client.get(path, headers={**AUTH, "X-GovAI-Citizen": OTHER_CITIZEN})
        assert other.status_code == 404
        assert EVIDENCE["document_title"] not in other.text
        assert (
            client.delete(
                f"/api/v1/conversations/{conversation_id}", headers=AUTH
            ).status_code
            == 204
        )
        assert client.get(path, headers=AUTH).status_code == 404


def test_failed_completion_cannot_save_citations_for_an_older_attempt():
    from app.memory.errors import MemoryUnavailableError

    result, bundle = grounded()
    pool = RecordingPool()
    pool.connection_record.rowcount = 0
    store = ConversationStore(pool, RING)
    with pytest.raises(MemoryUnavailableError, match="no longer pending"):
        store.complete_turn(CONVERSATION, TURN, result.answer, citation_bundle=bundle)
    assert len(pool.connection_record.calls) == 1
