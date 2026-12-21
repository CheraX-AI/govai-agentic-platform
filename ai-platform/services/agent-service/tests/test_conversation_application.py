"""Tests for the Application Agent's part of a saved turn: its shape, size and encryption."""

import json

from test_citation_persistence import CONVERSATION, RING, TURN, RecordingPool

from app.conversations.application import (
    MAX_APPLICATION_BYTES,
    application_record,
    record_flow,
    record_layout,
)
from app.conversations.store import ConversationStore
from app.memory.encryption import field_aad

FLOW = {"form_id": "demo_tin_registration", "form_version": "1.0", "draft_id": None, "stage": "consent"}
CARD = {"draft_id": "123e4567-e89b-42d3-a456-426614174000", "title": "TIN", "fields": [{"name": "email", "label": "Email"}]}


def test_record_holds_only_the_parts_the_turn_has():

    assert application_record(None, None, None) is None
    assert application_record(FLOW, [], None) == {"flow": FLOW}
    assert application_record(None, ("Yes", "No"), CARD) == {"options": ["Yes", "No"], "card": CARD}


def test_too_large_card_is_dropped_and_the_flow_kept():

    # Long Sinhala labels, far past the column's limit
    fields = []
    for number in range(400):
        fields.append({"name": f"field_{number}", "label": "ශ්‍රී" * 20})
    card = {**CARD, "fields": fields}

    assert application_record(FLOW, ["Yes"], card) == {"flow": FLOW}
    assert application_record(None, ["Yes"], card) is None


def test_largest_flow_fits_the_column():

    flow = {**FLOW, "form_id": "f" * 100, "draft_id": "d" * 100, "stage": "fields", "pending_fields": ["n" * 64] * 20}
    options = ["o" * 80] * 6

    record = application_record(flow, options, None)

    assert len(json.dumps(record).encode("utf-8")) <= MAX_APPLICATION_BYTES


def test_wrong_shapes_read_as_missing():

    assert record_flow(None) is None
    assert record_flow({"flow": "x"}) is None
    assert record_flow({"flow": FLOW}) == FLOW
    assert record_layout(None) == ([], None)
    assert record_layout({"options": "Yes", "card": ["x"]}) == ([], None)
    assert record_layout({"options": ["Yes"], "card": CARD}) == (["Yes"], CARD)


def test_part_is_sealed_in_the_answer_update_and_bound_to_its_turn():

    pool = RecordingPool()
    store = ConversationStore(pool, RING)
    record = application_record(FLOW, ["Yes", "No"], None)

    store.complete_turn(CONVERSATION, TURN, "May I use your saved details?", attempt=2, application=record)

    # Saved with the answer in the same guarded update, encrypted
    query, params = pool.connection_record.calls[0]
    assert "application_ciphertext = %s" in query and "attempt = %s" in query
    sealed = params[3]
    assert b"demo_tin_registration" not in sealed
    assert store.open_application(sealed, CONVERSATION, TURN) == record

    # Another turn's ciphertext does not open here
    assert store.open_application(sealed, CONVERSATION, "different-turn") is None


def test_unreadable_part_is_left_out():

    store = ConversationStore(None, RING)
    not_json = RING.seal_text("not json", field_aad(CONVERSATION, TURN, "application"))
    not_object = RING.seal_text("[1, 2]", field_aad(CONVERSATION, TURN, "application"))

    assert store.open_application(None, CONVERSATION, TURN) is None
    assert store.open_application(not_json, CONVERSATION, TURN) is None
    assert store.open_application(not_object, CONVERSATION, TURN) is None
