"""Contract test: the agent accepts exactly the blocks that backend/pkg/chatcontract accepts.

Both sides read the same cases from backend/pkg/chatcontract/testdata/blocks/*.json.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.blocks import (
    BLOCKS_ADAPTER,
    MAX_BLOCKS,
    MAX_REPLY_BYTES,
    MAX_TEXT_LENGTH,
    go_json_size,
    https_host,
)
from app.api.schemas import ChatResponse, TurnItem, to_chat_response

# The repository root is four folders above this file (tests, agent-service, services, ai-platform)
SHARED_CASES = Path(__file__).resolve().parents[4] / "backend" / "pkg" / "chatcontract" / "testdata" / "blocks"


# Helper functions

def load_cases():

    # Skip outside the full repository, e.g. when only agent-service is checked out
    if not SHARED_CASES.is_dir():
        pytest.skip("backend/pkg/chatcontract/testdata/blocks is not available")

    cases = {}
    for path in sorted(SHARED_CASES.glob("*.json")):
        with open(path, "r", encoding="utf-8") as file:
            cases[path.stem] = json.load(file)

    return cases


# Tests

def test_shared_fixtures_exist():

    cases = load_cases()

    assert len(cases) >= 40


@pytest.mark.parametrize("name", sorted(path.stem for path in SHARED_CASES.glob("*.json")))
def test_agent_agrees_with_go_on_every_fixture(name):

    case = load_cases()[name]
    assert case["valid"] == name.startswith("valid_")

    if case["valid"]:
        reply = ChatResponse.model_validate(case["reply"])
        assert reply.answer == case["reply"]["answer"]
    else:
        with pytest.raises(ValidationError):
            ChatResponse.model_validate(case["reply"])


def test_valid_blocks_round_trip_unchanged():

    case = load_cases()["valid_multi_block_multilingual"]
    reply = ChatResponse.model_validate(case["reply"])

    dumped = reply.model_dump(mode="json", exclude_none=True)

    assert dumped["blocks"] == case["reply"]["blocks"]
    assert dumped["blocks_version"] == 1


def test_turn_items_follow_the_same_rules():

    turn = {"seq": 1, "question": "Q?", "answer": "A.", "created_at": "2026-11-22T09:00:00Z"}

    assert TurnItem.model_validate(turn).blocks is None
    assert TurnItem.model_validate({**turn, "blocks_version": 1, "blocks": [{"type": "text", "text": "A."}]}).blocks
    with pytest.raises(ValidationError):
        TurnItem.model_validate({**turn, "blocks": [{"type": "text", "text": "A."}]})


def test_whole_reply_limit_drops_blocks_but_keeps_the_answer():

    # Twelve blocks of 2000 three-byte characters are over 64 KiB
    candidates = []
    for _ in range(MAX_BLOCKS):
        candidates.append({"type": "text", "text": "අ" * MAX_TEXT_LENGTH})
    blocks = BLOCKS_ADAPTER.validate_python(candidates)

    reply = to_chat_response("Synthetic answer.", None, blocks)

    assert reply.blocks is None
    assert reply.answer == "Synthetic answer."


def test_go_json_size_counts_go_escapes():

    content = {"text": "a&b<c> "}

    # Go writes &, <, > and
    assert go_json_size(content) == len('{"text":"a\\u0026b\\u003cc\\u003e\\u2028"}')
    assert MAX_REPLY_BYTES == 64 * 1024


def test_https_host_reads_the_raw_link():

    assert https_host("https://WWW.Test.GOV.LK/a?b#c") == ("www.test.gov.lk", "/a")
    assert https_host("https://www.google.com/maps/place") == ("www.google.com", "/maps/place")
    assert https_host("https://x.gov.lk:443/") == (None, None)
    assert https_host("https://a@x.gov.lk/") == (None, None)
    assert https_host("https://x.gov.lk/%2") == (None, None)
