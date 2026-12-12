"""GA-219 acceptance against a marked, disposable PostgreSQL test cluster only."""

import os
import runpy
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.workflow import build_graph
from app.conversations.models import ConversationNotFoundError
from app.conversations.retention import prune_batch, prune_legacy_batch
from app.conversations.service import ConversationService
from app.conversations.store import open_conversation_store
from app.memory.checkpointer import close_checkpointer, open_checkpointer
from app.memory.config import MemorySettings
from app.memory.encryption import KeyRing, create_serializer
from app.memory.errors import MemoryDataError
from app.memory.window import question_message

pytestmark = pytest.mark.skipif(
    os.environ.get("GOVAI_PRIVACY_POSTGRES_TEST") != "1",
    reason="Run scripts/check_privacy_postgres.py for isolated database acceptance",
)
PERSONAL = "199512345678 N1234567 0771234567 synthetic@example.test"
KEY = b"s" * 32
TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
ADMIN_URL = "postgresql://postgres@privacy-postgres:5432/postgres"


# The Docker runner supplies a private hostname and an explicit cluster marker.
# No real .env, configurable server URL or existing database is used by this suite.


@pytest.fixture(scope="module")
def database():
    name = "ga219_privacy_" + uuid.uuid4().hex
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        marker = admin.execute("SHOW cluster_name").fetchone()[0]
        assert marker == "govai-privacy-disposable", "Refusing a non-test cluster"
        exists = admin.execute(
            "SELECT 1 FROM pg_roles WHERE rolname IN (%s, %s)",
            ("govai_agent_owner", "govai_agent_app"),
        ).fetchone()
        assert exists is None, "A fresh disposable cluster is required"
        admin.execute("CREATE ROLE govai_agent_owner LOGIN NOSUPERUSER NOCREATEDB")
        admin.execute(
            "CREATE ROLE govai_agent_app LOGIN NOSUPERUSER NOCREATEDB "
            "NOCREATEROLE NOREPLICATION NOBYPASSRLS"
        )
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER govai_agent_owner").format(
                sql.Identifier(name)
            )
        )
        admin.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                sql.Identifier(name)
            )
        )
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO govai_agent_app").format(
                sql.Identifier(name)
            )
        )
    owner_url = f"postgresql://govai_agent_owner@privacy-postgres:5432/{name}"
    app_url = f"postgresql://govai_agent_app@privacy-postgres:5432/{name}"
    with psycopg.connect(owner_url, autocommit=True, row_factory=dict_row) as owner:
        PostgresSaver(owner).setup()
        owner.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        owner.execute("GRANT USAGE ON SCHEMA public TO govai_agent_app")
        statements = Path("scripts/memory_tables.sql").read_text(encoding="utf-8")
        with owner.transaction():
            owner.execute(statements)
    return SimpleNamespace(owner_url=owner_url, app_url=app_url)


@pytest.fixture
def owner(database):
    with psycopg.connect(
        database.owner_url, autocommit=True, row_factory=dict_row
    ) as connection:
        connection.execute("TRUNCATE conversations CASCADE")
        connection.execute("TRUNCATE checkpoint_writes, checkpoint_blobs, checkpoints")
        yield connection


@pytest.fixture
def conversations(database, owner):
    settings = MemorySettings(database_url=database.app_url, data_key=KEY, max_turns=3)
    ring = KeyRing(1, {1: KEY})
    store = open_conversation_store(settings, ring)
    saver = open_checkpointer(settings, create_serializer(ring))
    service = ConversationService(store, saver, 3, 45, 600)
    try:
        yield service
    finally:
        service.close()
        close_checkpointer(saver)


class SyntheticAgent:
    def answer(self, question, **kwargs):
        return KnowledgeAnswer(
            answer="Synthetic answer: " + question,
            scope="govai_documents",
            prompt_version="test",
        )


def answer(service):
    started = service.start("synthetic-owner", None, PERSONAL)
    graph = build_graph(SyntheticAgent(), service.checkpointer, max_turns=3)
    result = graph.invoke(
        {"messages": [question_message(PERSONAL, started.turn_id)]},
        config={
            "configurable": {"thread_id": started.conversation_id},
            "metadata": {**service.run_metadata(started), "private_question": PERSONAL},
        },
        durability="exit",
    )
    assert result["failure"] is None
    service.complete(started, result["reply"].content)
    return started.conversation_id


def assert_no_original(value):

    # Original encrypted source turns are checked separately by decrypting them.

    assert all(item not in str(value) for item in PERSONAL.split())


def age(owner, conversation_id):
    owner.execute(
        "UPDATE conversations SET last_turn_at = clock_timestamp() - interval '60 days' "
        "WHERE id = %s",
        (conversation_id,),
    )


def citation_answer(conversations):
    from test_citation_persistence import grounded

    result, bundle = grounded()
    started = conversations.start(
        "synthetic-owner", None, "Synthetic citation question?"
    )
    conversations.complete(started, result.answer, citation_bundle=bundle)
    return started, result, bundle


def test_citations_are_encrypted_atomic_owner_scoped_and_replayable(
    conversations, owner
):
    started, result, bundle = citation_answer(conversations)
    row = owner.execute(
        "SELECT status, answer_ciphertext, citations_ciphertext FROM conversation_turns "
        "WHERE turn_id = %s",
        (started.turn_id,),
    ).fetchone()
    assert row["status"] == "completed"
    sealed = bytes(row["citations_ciphertext"])
    assert bundle.references[0].document_id.encode() not in sealed
    assert bundle.references[0].title.encode() not in sealed
    turns, _ = conversations.turns("synthetic-owner", started.conversation_id, None, 20)
    assert turns[0].answer == result.answer
    assert turns[0].citation_bundle == bundle
    replay = conversations.start(
        "synthetic-owner", started.conversation_id, "Synthetic citation question?"
    )
    assert replay.replayed_citations == bundle
    with pytest.raises(ConversationNotFoundError):
        conversations.turns("different-owner", started.conversation_id, None, 20)

    # Reapplying owner setup must preserve saved snapshots and runtime grants.

    owner.execute(Path("scripts/memory_tables.sql").read_text(encoding="utf-8"))
    assert (
        conversations.turns("synthetic-owner", started.conversation_id, None, 20)[0][
            0
        ].citation_bundle
        == bundle
    )


def test_citation_ciphertext_swaps_fail_without_losing_the_answer(conversations, owner):
    first, result, _ = citation_answer(conversations)
    second, _, _ = citation_answer(conversations)
    owner.execute(
        "UPDATE conversation_turns SET citations_ciphertext = "
        "(SELECT citations_ciphertext FROM conversation_turns WHERE turn_id = %s) "
        "WHERE turn_id = %s",
        (first.turn_id, second.turn_id),
    )
    turns, _ = conversations.turns("synthetic-owner", second.conversation_id, None, 20)
    assert turns[0].answer == result.answer
    assert turns[0].citation_bundle is None


def test_key_rotation_reseals_citation_snapshots_and_keeps_their_provenance(
    conversations, owner
):
    started, result, bundle = citation_answer(conversations)
    rotation = runpy.run_path("scripts/reencrypt_memory.py")
    new_ring = KeyRing(2, {1: KEY, 2: b"n" * 32})
    assert rotation["reseal_turns"](owner, new_ring) == 1
    assert rotation["reseal_titles"](owner, new_ring) == 1
    assert rotation["count_old"](owner, 2) == 0
    row = owner.execute(
        "SELECT citations_ciphertext FROM conversation_turns WHERE turn_id = %s",
        (started.turn_id,),
    ).fetchone()
    assert bytes(row["citations_ciphertext"])[0] == 2
    conversations.store.ring = new_ring
    turns, _ = conversations.turns("synthetic-owner", started.conversation_id, None, 20)
    assert turns[0].answer == result.answer
    assert turns[0].citation_bundle == bundle


def row_count(owner, table, conversation_id):
    key = "id" if table == "conversations" else "thread_id"
    row = owner.execute(
        sql.SQL("SELECT count(*) AS n FROM {} WHERE {} = %s").format(
            sql.Identifier(table), sql.Identifier(key)
        ),
        (conversation_id,),
    ).fetchone()
    return row["n"]


# Exercise the real graph, encrypted serializer, SQL adapter and restricted login.


def test_source_is_encrypted_and_derived_checkpoint_is_masked(owner, conversations):
    cid = answer(conversations)
    turns, _ = conversations.turns("synthetic-owner", cid, None, 10)
    assert turns[0].question == PERSONAL
    raw = owner.execute("SELECT * FROM conversation_turns").fetchall()
    assert_no_original(raw)
    for table in TABLES:
        rows = owner.execute(
            sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
        ).fetchall()
        assert_no_original(rows)
        if table != "checkpoints":
            assert all(
                row["type"] == "empty" or "+aesgcm-k1" in row["type"] for row in rows
            )
    checkpoint = conversations.checkpointer.get_tuple(
        {"configurable": {"thread_id": cid}}
    )
    assert_no_original(checkpoint.checkpoint["channel_values"])
    assert "[NIC]" in str(checkpoint.checkpoint["channel_values"])
    assert "private_question" not in checkpoint.metadata
    assert row_count(owner, "checkpoint_blobs", cid) > 0


def test_another_citizen_cannot_read_delete_or_replace_memory(owner, conversations):
    cid = answer(conversations)
    for operation in (
        lambda: conversations.turns("other-citizen", cid, None, 10),
        lambda: conversations.delete("other-citizen", cid),
        lambda: conversations.start("other-citizen", cid, "Unrelated question?"),
    ):
        with pytest.raises(ConversationNotFoundError):
            operation()
    assert row_count(owner, "conversations", cid) == 1
    assert row_count(owner, "checkpoints", cid) > 0


def test_plaintext_legacy_blob_is_discarded_and_source_turns_restore(
    owner, conversations, caplog
):
    cid = answer(conversations)
    changed = owner.execute(
        "UPDATE checkpoint_blobs SET type = 'json', blob = %s "
        "WHERE thread_id = %s AND channel = 'messages'",
        (b'{"text":"synthetic@example.test"}', cid),
    )
    assert changed.rowcount > 0
    started = conversations.start("synthetic-owner", cid, "A different follow-up?")
    restored = conversations.earlier_state(started)
    assert PERSONAL in str(restored["messages"])
    assert all(row_count(owner, table, cid) == 0 for table in TABLES)
    assert_no_original(caplog.text)
    conversations.fail(started)


@pytest.mark.parametrize("marker", [None, True, "1"])
def test_legacy_inline_state_is_rebuilt_and_owner_cleanup_preserves_sources(
    owner, conversations, marker
):
    current = answer(conversations)
    legacy = answer(conversations)
    owner.execute(
        "UPDATE checkpoints SET metadata = jsonb_strip_nulls(metadata || %s), "
        "checkpoint = jsonb_set(checkpoint, '{channel_values,scalar}', to_jsonb(%s::text)) "
        "WHERE thread_id = %s",
        (Jsonb({"privacy_version": marker}), PERSONAL, legacy),
    )
    with pytest.raises(MemoryDataError, match="Legacy checkpoint"):
        conversations.checkpointer.get_tuple({"configurable": {"thread_id": legacy}})
    assert prune_legacy_batch(owner) == 1
    assert row_count(owner, "checkpoints", legacy) > 0
    assert prune_legacy_batch(owner, apply=True) == 1
    assert all(row_count(owner, table, legacy) == 0 for table in TABLES)
    assert row_count(owner, "checkpoints", current) > 0
    assert row_count(owner, "conversations", legacy) == 1
    turns, _ = conversations.turns("synthetic-owner", legacy, None, 10)
    assert turns[0].question == PERSONAL
    started = conversations.start("synthetic-owner", legacy, "A different follow-up?")
    assert PERSONAL in str(conversations.earlier_state(started)["messages"])
    conversations.fail(started)


def test_runtime_cannot_rewrite_encrypted_questions_or_create_tables(database, owner):
    with psycopg.connect(database.app_url, autocommit=True) as runtime:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute(
                "UPDATE conversation_turns SET question_ciphertext = 'x'::bytea"
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute("CREATE TABLE unauthorized_table (value text)")


def test_retention_dry_run_then_removes_source_and_all_derived_rows(
    owner, conversations
):
    cid = answer(conversations)
    age(owner, cid)
    assert prune_batch(owner, 30) == 1
    assert row_count(owner, "conversations", cid) == 1
    assert prune_batch(owner, 30, apply=True) == 1
    assert row_count(owner, "conversations", cid) == 0
    assert (
        owner.execute("SELECT count(*) AS n FROM conversation_turns").fetchone()["n"]
        == 0
    )
    assert all(row_count(owner, table, cid) == 0 for table in TABLES)


def test_retention_skips_active_and_locked_conversations(
    database, owner, conversations
):
    pending = conversations.start("synthetic-owner", None, PERSONAL)
    age(owner, pending.conversation_id)
    assert prune_batch(owner, 30, apply=True) == 0
    cid = answer(conversations)
    age(owner, cid)
    with psycopg.connect(database.owner_url) as other, other.transaction():
        other.execute("SELECT id FROM conversations WHERE id = %s FOR UPDATE", (cid,))
        assert prune_batch(owner, 30, apply=True) == 0
    assert prune_batch(owner, 30, apply=True) == 1
    assert row_count(owner, "conversations", pending.conversation_id) == 1


def test_retention_database_error_rolls_back_every_delete(owner, conversations):
    cid = answer(conversations)
    age(owner, cid)
    owner.execute(
        "CREATE FUNCTION fail_privacy_delete() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Synthetic retention failure'; END $$"
    )
    owner.execute(
        "CREATE TRIGGER fail_privacy_delete BEFORE DELETE ON conversations "
        "FOR EACH ROW EXECUTE FUNCTION fail_privacy_delete()"
    )
    try:
        with pytest.raises(psycopg.errors.RaiseException):
            prune_batch(owner, 30, apply=True)
        assert row_count(owner, "conversations", cid) == 1
        assert row_count(owner, "checkpoint_blobs", cid) > 0
        assert row_count(owner, "checkpoints", cid) > 0
    finally:
        owner.execute("DROP TRIGGER fail_privacy_delete ON conversations")
        owner.execute("DROP FUNCTION fail_privacy_delete()")
