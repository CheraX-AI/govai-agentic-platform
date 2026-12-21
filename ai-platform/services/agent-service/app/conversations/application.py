"""The Application Agent's part of a saved turn: the flow after it, and the reply's choices and draft card."""

import json

# JSON bytes that fit conversation_turns.application_ciphertext (16413 bytes sealed)
MAX_APPLICATION_BYTES = 16384


# Public functions

def application_record(flow, options, card):
    """The part to save with a turn, as a dict; None when the turn has no application part.

    Every part holds IDs, names and labels only, never a field value.
    """

    # Only the parts the turn has
    record = {}
    if flow:
        record["flow"] = flow
    if options:
        record["options"] = list(options)
    if card:
        record["card"] = card
    if not record:
        return None

    # Many long labels can make the card too large; the flow is small and matters most, so it is kept
    if json_size(record) > MAX_APPLICATION_BYTES:
        record = {"flow": flow} if flow else None

    return record


def record_flow(record):
    """The flow saved in a record, as a dict; None when there is none."""

    flow = record.get("flow") if isinstance(record, dict) else None
    if not isinstance(flow, dict):
        return None

    return flow


def record_layout(record):
    """The choices and draft card saved in a record; empty when there are none."""

    if not isinstance(record, dict):
        return [], None

    # Anything of the wrong shape counts as missing; the blocks check the rest
    options = record.get("options")
    card = record.get("card")
    options = options if isinstance(options, list) else []
    card = card if isinstance(card, dict) else None

    return options, card


# Helper functions

def json_size(value):

    size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    return size
