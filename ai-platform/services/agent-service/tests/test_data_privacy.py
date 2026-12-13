"""GA-219: inspect actual storage bindings, diagnostics and tracing boundaries."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager, contextmanager

import pytest
from fastapi.testclient import TestClient
from govai_observability import PrivacyFilter, configure_privacy
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import empty_checkpoint
from langsmith import get_tracing_context, traceable, tracing_context

from app.api.config import AgentAPISettings
from app.api.main import create_app
from app.conversations.models import START_NEW
from app.conversations.retention import prune_batch
from app.conversations.store import ConversationStore
from app.memory.encryption import KeyRing, create_serializer, field_aad
from app.memory.errors import MemoryDataError
from app.memory.privacy import PrivatePostgresSaver

PERSONAL = "199512345678 N1234567 0771234567 synthetic@example.test"
SECRET = "synthetic-service-secret-not-a-real-credential"
CID = "88888888-1111-4444-8888-111111111111"
TID = "99999999-1111-4444-8888-111111111111"
KEY = b"s" * 32


# The PostgreSQL adapter and its encryption serializer are real. Only the transport
# cursor is replaced, so assertions inspect the actual SQL-bound representations.


class RecordingCursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.executed = []
        self.batches = []
        self.rowcount = 1

    async def executemany(self, sql, values):
        self.batches.extend(list(values))

    async def execute(self, sql, values):
        self.executed.append((sql, values))


class RecordingSaver(PrivatePostgresSaver):
    @asynccontextmanager
    async def _cursor(self, **kwargs):
        yield self.recorder


def test_real_checkpoint_adapter_masks_and_encrypts_scalar_channels():
    async def exercise():
        saver = RecordingSaver(None, serde=create_serializer(KeyRing(1, {1: KEY})))
        saver.recorder = RecordingCursor()
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {
            "messages": [HumanMessage(content=PERSONAL)],
            "scalar": PERSONAL,
            "numeric": 199512345678,
            "failure": None,
        }
        versions = {key: "1" for key in checkpoint["channel_values"]}
        config = {
            "configurable": {"thread_id": CID, "checkpoint_ns": ""},
            "metadata": {
                "question": PERSONAL,
                "authorization": SECRET,
                "turn_id": TID,
                "attempt": 1,
            },
        }
        saved_config = await saver.aput(
            config, checkpoint, {"source": "loop", "step": 1}, versions
        )
        assert saver.recorder.batches
        for row in saver.recorder.batches:
            assert "+aesgcm-k1" in row[-2]
            assert all(value.encode() not in row[-1] for value in PERSONAL.split())
            restored = saver.serde.loads_typed((row[-2], row[-1]))
            assert all(value not in str(restored) for value in PERSONAL.split())
        _, parameters = saver.recorder.executed[-1]
        assert parameters[-2].obj["channel_values"] == {}
        metadata = parameters[-1].obj
        assert metadata["turn_id"] == TID
        assert metadata["attempt"] == 1
        assert PERSONAL not in json.dumps(metadata)
        assert SECRET not in json.dumps(metadata)
        assert checkpoint["channel_values"]["scalar"] == PERSONAL
        await saver.aput_writes(
            saved_config, [("messages", [HumanMessage(content=PERSONAL)])], TID
        )
        assert all(
            value.encode() not in str(saver.recorder.batches).encode()
            for value in PERSONAL.split()
        )

    asyncio.run(exercise())


def test_plaintext_checkpoint_blobs_are_rejected():
    serializer = create_serializer(KeyRing(1, {1: KEY}))
    with pytest.raises(MemoryDataError, match="Unencrypted"):
        serializer.loads_typed(("json", json.dumps({"text": PERSONAL}).encode()))


@pytest.mark.parametrize(
    "current,keys",
    [(1, {1: b"s" * 16}), (1, {1: b"s" * 24}), (True, {1: KEY}), (0, {0: KEY})],
)
def test_invalid_or_weaker_encryption_keys_are_rejected(current, keys):
    with pytest.raises(ValueError):
        KeyRing(current, keys)


class RecordingConnection:
    def __init__(self, fail=False):
        self.commands = []
        self.fail = fail
        self.committed = False
        self.rolled_back = False

    @contextmanager
    def transaction(self):
        try:
            yield
            self.committed = True
        except Exception:
            self.rolled_back = True
            raise

    def execute(self, sql, values=()):
        self.commands.append((sql, values))
        if self.fail and sql.startswith("DELETE FROM conversations"):
            raise RuntimeError(SECRET)
        self.rowcount = 1
        return self

    def fetchall(self):
        return [{"id": CID}]

    def fetchone(self):
        return {"id": CID}


class RecordingPool:
    def __init__(self, connection):
        self.recording = connection

    @contextmanager
    def connection(self):
        yield self.recording


def test_source_turns_remain_encrypted_and_bound_to_their_owner_fields():
    connection = RecordingConnection()
    ring = KeyRing(1, {1: KEY})
    store = ConversationStore(RecordingPool(connection), ring)
    store.create(connection, "synthetic-citizen", CID, PERSONAL)
    started = store.apply(connection, CID, PERSONAL, True, None, None, START_NEW, None)
    store.complete_turn(CID, started.turn_id, PERSONAL, {"task": PERSONAL})
    assert not any(PERSONAL in str(parameters) for _, parameters in connection.commands)
    title = connection.commands[0][1][-1]
    assert ring.unseal_text(title, field_aad(CID, "title")) == PERSONAL
    with pytest.raises(MemoryDataError):
        ring.unseal_text(title, field_aad("another-citizen-conversation", "title"))


def test_retention_defaults_to_dry_run_and_apply_invalidates_both_stores():
    connection = RecordingConnection()
    assert prune_batch(connection, 30) == 1
    assert all("DELETE" not in sql for sql, _ in connection.commands)
    connection = RecordingConnection()
    assert prune_batch(connection, 30, apply=True) == 1
    statements = [sql for sql, _ in connection.commands]
    assert "SKIP LOCKED" in statements[0]
    assert "interval '10 minutes'" in statements[0]
    assert [sql.split()[2] for sql in statements[1:]] == [
        "checkpoint_writes",
        "checkpoint_blobs",
        "checkpoints",
        "conversations",
    ]
    assert connection.committed
    failure = RecordingConnection(fail=True)
    with pytest.raises(RuntimeError):
        prune_batch(failure, 30, apply=True)
    assert failure.rolled_back and not failure.committed


@pytest.mark.parametrize("days", [0, -1, 3651, True, "30"])
def test_retention_rejects_unapproved_limits_without_querying(days):
    connection = RecordingConnection()
    with pytest.raises(ValueError):
        prune_batch(connection, days, apply=True)
    assert connection.commands == []


# Inspect structured records, not just formatted output. Debug messages, traceback
# bodies, arbitrary extras and token-like data must not survive the log boundary.


def test_diagnostics_drop_content_even_in_debug_mode(caplog):
    caplog.set_level(logging.DEBUG)
    configure_privacy()
    logger = logging.getLogger("app.privacy_test")
    try:
        raise ValueError(PERSONAL + SECRET)
    except ValueError:
        logger.exception(PERSONAL, extra={"body": PERSONAL, "authorization": SECRET})
    logger.info(
        "chat request finished",
        extra={
            "request_id": PERSONAL,
            "model": SECRET,
            "total_ms": 12,
            "steps_ms": {"answer": 10, PERSONAL: SECRET},
        },
    )
    records = [record for record in caplog.records if record.name == "app.privacy_test"]
    assert records and any(
        record.getMessage() == "chat request finished" for record in records
    )
    for record in records:
        assert record.exc_info is None
        assert PERSONAL not in str(record.__dict__)
        assert SECRET not in str(record.__dict__)
    assert records[-1].total_ms == 12


@pytest.mark.parametrize(
    "event",
    [
        "application form version changed",
        "citizen ticket invalid",
        "document extracted",
        "mcp tool called",
    ],
)
def test_dev_diagnostic_labels_survive_without_personal_values(event):
    record = logging.LogRecord("app.dev_boundary", logging.INFO, "", 0, event, (), None)
    record.__dict__.update(
        ticket=SECRET,
        authorization=SECRET,
        value=PERSONAL,
        engine=PERSONAL,
        duration_ms=12,
    )

    # Keep reviewed event labels and bounded timing; arbitrary service extras
    # remain private even when the new application or extraction code emits them.

    PrivacyFilter().filter(record)
    assert record.getMessage() == event
    assert record.duration_ms == 12
    assert PERSONAL not in str(record.__dict__)
    assert SECRET not in str(record.__dict__)


def test_access_log_formatter_stays_usable_without_ip_or_query_values():
    from uvicorn.logging import AccessFormatter

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        "%s %s %s %s %s",
        ("192.0.2.1", "POST", "/chat?email=" + PERSONAL, "1.1", 200),
        None,
    )
    PrivacyFilter().filter(record)
    formatted = AccessFormatter("%(message)s").format(record)
    assert PERSONAL not in formatted
    assert "192.0.2.1" not in formatted
    assert "200" in formatted


def test_citizen_request_disables_even_explicit_parent_tracing(monkeypatch):
    exports = []
    monkeypatch.setattr(
        "langsmith.Client.create_run", lambda *args, **kwargs: exports.append(kwargs)
    )
    monkeypatch.setattr(
        "langsmith.Client.update_run", lambda *args, **kwargs: exports.append(kwargs)
    )
    observed = []

    class Graph:
        @traceable
        def invoke(self, state, config):
            observed.append(get_tracing_context()["enabled"])
            return {"reply": AIMessage(content="Approved guidance."), "failure": None}

    settings = AgentAPISettings(
        auth_mode="bearer", token="synthetic-test-service-token-123456"
    )
    app = create_app(graph=Graph(), settings=settings)
    with tracing_context(enabled=True), TestClient(app) as client:
        response = client.post(
            "/api/v1/chat",
            json={"message": PERSONAL},
            headers={
                "Authorization": "Bearer synthetic-test-service-token-123456",
                "X-GovAI-Citizen": "synthetic-citizen",
            },
        )
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert client.get("/health").headers["Cache-Control"] == "no-store"
    assert observed == [False]
    assert exports == []
