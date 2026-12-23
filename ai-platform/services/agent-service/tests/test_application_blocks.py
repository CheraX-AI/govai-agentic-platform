"""Tests for the blocks of an Application Agent reply and how the API picks them; all data is synthetic."""

from app.api.blocks import CHOICE_QUESTION, application_blocks
from app.api.main import reply_blocks

DRAFT_ID = "123e4567-e89b-42d3-a456-426614174000"
CARD = {"draft_id": DRAFT_ID, "title": "Synthetic Registration", "fields": [{"name": "full_name", "label": "Full name"}]}
OPTIONS = ["Confirm application", "Edit a detail", "Cancel application"]


def dumped(blocks):

    data = []
    for block in blocks:
        data.append(block.model_dump(exclude_none=True))

    return data


def test_text_card_and_choices_come_in_order():

    blocks = dumped(application_blocks("Please check the details.", OPTIONS, CARD))

    assert [block["type"] for block in blocks] == ["text", "application_draft", "clarification"]
    assert blocks[0]["text"] == "Please check the details."
    assert blocks[1]["draft_id"] == DRAFT_ID
    assert blocks[2]["question"] == CHOICE_QUESTION
    assert [option["label"] for option in blocks[2]["options"]] == OPTIONS


def test_a_single_option_is_not_a_choice():

    blocks = dumped(application_blocks("Saved.", ["Only one"], CARD))

    assert [block["type"] for block in blocks] == ["text", "application_draft"]


def test_plain_text_needs_no_blocks():

    assert application_blocks("Please tell me your email.") is None


def test_a_card_with_a_value_is_dropped():

    card = {**CARD, "fields": [{"name": "full_name", "label": "Full name", "value": "Synthetic Citizen"}]}

    assert application_blocks("Please check.", OPTIONS, card) is None


def test_the_api_uses_the_application_blocks_for_an_application_turn():

    result = {"reply_options": OPTIONS, "draft_card": CARD, "intent": "service_request"}

    blocks = dumped(reply_blocks(result, "Please check the details."))

    assert blocks[1]["type"] == "application_draft"


def test_other_answers_keep_their_own_layout():

    result = {"reply_options": None, "draft_card": None, "intent": "service_request"}

    blocks = reply_blocks(result, "Plain answer without a list.")

    assert blocks is None or all(block.type != "application_draft" for block in blocks)


def test_each_turn_starts_without_the_last_card_or_choices():

    from types import SimpleNamespace

    from app.api.main import run_in_conversation
    from app.deadline import Deadline

    seen = {}

    class Conversations:

        def earlier_state(self, started):

            # A checkpoint that still holds the previous reply's card and choices
            return {"messages": [], "reply_options": OPTIONS, "draft_card": CARD}

        def run_metadata(self, started):

            return {}

    class Graph:

        def invoke(self, graph_input, config=None, durability=None):

            seen.update(graph_input)
            return {}

    state = SimpleNamespace(conversations=Conversations(), memory_graph=Graph())
    started = SimpleNamespace(turn_id="t1", conversation_id="c1")

    run_in_conversation(state, started, "Hello", {}, Deadline(20))

    assert seen["reply_options"] is None
    assert seen["draft_card"] is None
