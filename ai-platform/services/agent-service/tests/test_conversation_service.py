"""Tests for app/conversations/service.py, with the fake store and the in-memory checkpointer."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import empty_checkpoint

from app.conversations.models import (
    COMPLETED,
    FAILED,
    PENDING,
    START_NEW,
    START_REOPEN,
    ConversationBusyError,
    ConversationNotFoundError,
)
from app.conversations.service import ConversationService
from app.memory.errors import MemoryUnavailableError
from fake_checkpointer import FakeCheckpointer, make_serializer
from fake_conversations import FakeConversationStore

CITIZEN = "citizen-a"
CONVERSATION_ID = "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"
MESSAGE_ID = "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"
OTHER_MESSAGE_ID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
OTHER_CITIZEN = "citizen-b"
MAX_TURNS = 2
IN_FLIGHT = 90
REPLAY = 600


# Fixtures

@pytest.fixture
def service():

    created = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY)

    return created


def answered_turn(service, question, conversation_id=None, subject=CITIZEN):

    # Ask and answer one question
    started = service.start(subject, conversation_id, question)
    service.complete(started, f"Answer to: {question}")

    return started


def remember(service, conversation_id, started=None):

    # Some short-term state, tagged as the graph run of started would save it (untagged without one)
    saved = empty_checkpoint()
    saved["channel_values"] = {"messages": [HumanMessage(content="Synthetic question?")]}
    metadata = service.run_metadata(started) if started is not None else {}
    config = {"configurable": {"thread_id": conversation_id, "checkpoint_ns": ""}, "metadata": metadata}
    service.checkpointer.put(config, saved, {}, {})


def is_remembered(service, conversation_id):

    found = service.checkpointer.get_tuple({"configurable": {"thread_id": conversation_id}}) is not None

    return found


# Starting turns

def test_first_message_creates_a_conversation_for_the_citizen(service):

    started = service.start(CITIZEN, None, "Synthetic question?")

    assert started.created
    assert started.kind == START_NEW
    assert service.store.owns(CITIZEN, started.conversation_id)
    assert service.store.statuses(started.conversation_id) == [PENDING]


def test_another_citizens_conversation_is_not_found(service):

    started = answered_turn(service, "Synthetic question?")

    with pytest.raises(ConversationNotFoundError):
        service.start(OTHER_CITIZEN, started.conversation_id, "Synthetic question?")


def test_same_question_while_pending_is_busy(service):

    started = service.start(CITIZEN, None, "Synthetic question?")

    with pytest.raises(ConversationBusyError):
        service.start(CITIZEN, started.conversation_id, "Synthetic question?")


def test_failed_question_is_reopened_not_added_twice(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    service.fail(started)

    retried = service.start(CITIZEN, started.conversation_id, "Synthetic question?")

    assert retried.kind == START_REOPEN
    assert retried.turn_id == started.turn_id
    assert service.store.statuses(started.conversation_id) == [PENDING]


def test_quick_repeat_replays_the_stored_answer_and_a_later_one_is_new(service):

    started = answered_turn(service, "Synthetic question?")

    replayed = service.start(CITIZEN, started.conversation_id, "Synthetic question?")
    service.store.advance(REPLAY + 1)
    later = service.start(CITIZEN, started.conversation_id, "Synthetic question?")

    assert replayed.replayed_answer == "Answer to: Synthetic question?"
    assert later.kind == START_NEW
    assert service.store.statuses(started.conversation_id) == [COMPLETED, PENDING]


def test_abandoned_pending_question_can_be_asked_again(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    service.store.advance(IN_FLIGHT + 1)

    retried = service.start(CITIZEN, started.conversation_id, "Synthetic question?")

    assert retried.kind == START_REOPEN
    assert retried.turn_id == started.turn_id


# Restoring short-term memory

def test_restore_gives_the_last_answered_turns_oldest_first(service):

    started = answered_turn(service, "One?")
    for question in ("Two?", "Three?"):
        answered_turn(service, question, started.conversation_id)
    failed = service.start(CITIZEN, started.conversation_id, "Four?")
    service.fail(failed)

    messages = service.restore(started.conversation_id)["messages"]

    assert [type(message) for message in messages] == [HumanMessage, AIMessage, HumanMessage, AIMessage]
    assert [message.content for message in messages] == ["Two?", "Answer to: Two?", "Three?", "Answer to: Three?"]


# Keeping short-term memory in step with the turns

def test_new_conversation_needs_no_earlier_messages(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    service.checkpointer.errors["get_tuple"] = AssertionError("a new conversation has no checkpoint to read")

    assert service.earlier_state(started)["messages"] == []


def test_current_checkpoint_is_used_without_reading_the_turns(service):

    first = answered_turn(service, "One?")
    remember(service, first.conversation_id, first)
    service.store.errors["recent_turns"] = AssertionError("the turns must not be read")

    started = service.start(CITIZEN, first.conversation_id, "Two?")

    assert service.earlier_state(started)["messages"] == []
    assert is_remembered(service, first.conversation_id)


def test_missing_checkpoint_is_restored_from_the_turns(service):

    first = answered_turn(service, "One?")
    started = service.start(CITIZEN, first.conversation_id, "Two?")

    messages = service.earlier_state(started)["messages"]

    assert [message.content for message in messages] == ["One?", "Answer to: One?"]


def test_checkpoint_of_another_turn_is_deleted_and_restored(service):

    first = answered_turn(service, "One?")
    failed = service.start(CITIZEN, first.conversation_id, "Two?")
    remember(service, first.conversation_id, failed)
    service.fail(failed)
    started = service.start(CITIZEN, first.conversation_id, "Three?")

    messages = service.earlier_state(started)["messages"]

    assert [message.content for message in messages] == ["One?", "Answer to: One?"]
    assert not is_remembered(service, first.conversation_id)


def test_different_question_while_one_runs_is_busy(service):

    first = service.start(CITIZEN, None, "One?")

    with pytest.raises(ConversationBusyError):
        service.start(CITIZEN, first.conversation_id, "Two?")


def test_run_that_outlived_the_in_flight_window_cannot_save_and_its_memory_is_rebuilt(service):

    first = answered_turn(service, "One?")
    conversation_id = first.conversation_id

    # The second run hangs past the window, so the third question marks it failed and runs alone
    second = service.start(CITIZEN, conversation_id, "Two?")
    service.store.advance(IN_FLIGHT + 1)
    third = service.start(CITIZEN, conversation_id, "Three?")
    remember(service, conversation_id, third)
    service.complete(third, "Answer to: Three?")

    # The late run cannot save, and its checkpoint is not trusted
    remember(service, conversation_id, second)
    with pytest.raises(MemoryUnavailableError):
        service.complete(second, "Answer to: Two?")

    started = service.start(CITIZEN, conversation_id, "Four?")
    messages = service.earlier_state(started)["messages"]

    assert service.store.statuses(conversation_id) == [COMPLETED, FAILED, COMPLETED, PENDING]
    assert [message.content for message in messages] == ["One?", "Answer to: One?", "Three?", "Answer to: Three?"]


def test_stale_attempt_of_a_reopened_turn_cannot_save_or_fail_it(service):

    first = service.start(CITIZEN, None, "One?", message_id=MESSAGE_ID)
    service.fail(first)
    retried = service.start(CITIZEN, first.conversation_id, "One?", message_id=MESSAGE_ID)

    # The first attempt finishes late: it changes nothing, and the retry still saves
    service.fail(first)
    with pytest.raises(MemoryUnavailableError):
        service.complete(first, "Late answer.")
    service.complete(retried, "Answer to: One?")

    assert retried.attempt == 2
    assert service.store.statuses(first.conversation_id) == [COMPLETED]


def test_checkpoint_of_an_older_attempt_is_not_current(service):

    first = service.start(CITIZEN, None, "One?", message_id=MESSAGE_ID)
    service.fail(first)
    retried = service.start(CITIZEN, first.conversation_id, "One?", message_id=MESSAGE_ID)
    service.complete(retried, "Answer to: One?")

    # Only the first attempt's memory was saved, so it is rebuilt from the stored answer
    remember(service, first.conversation_id, first)
    started = service.start(CITIZEN, first.conversation_id, "Two?")
    messages = service.earlier_state(started)["messages"]

    assert [message.content for message in messages] == ["One?", "Answer to: One?"]


# Message IDs chosen by the app

def test_app_chosen_conversation_id_is_created_for_the_citizen(service):

    started = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)

    assert started.created
    assert started.conversation_id == CONVERSATION_ID
    assert service.store.owns(CITIZEN, CONVERSATION_ID)


def test_unknown_conversation_id_without_a_message_id_is_not_found(service):

    with pytest.raises(ConversationNotFoundError):
        service.start(CITIZEN, CONVERSATION_ID, "One?")


def test_another_citizens_id_is_not_found_even_with_a_message_id(service):

    service.start(OTHER_CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)

    with pytest.raises(ConversationNotFoundError):
        service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=OTHER_MESSAGE_ID)

    assert service.store.owns(OTHER_CITIZEN, CONVERSATION_ID)


def test_first_message_retry_gets_the_stored_answer_and_no_second_conversation(service):

    first = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)
    service.complete(first, "Answer to: One?")
    service.store.advance(REPLAY * 10)

    retried = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)

    assert retried.replayed_answer == "Answer to: One?"
    assert not retried.created
    assert service.store.conversation_ids(CITIZEN) == [CONVERSATION_ID]
    assert service.store.statuses(CONVERSATION_ID) == [COMPLETED]


def test_retry_while_the_first_attempt_runs_is_busy(service):

    service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)

    with pytest.raises(ConversationBusyError):
        service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)


def test_retry_of_an_older_failed_message_is_asked_at_the_end_and_then_replayed(service):

    first = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)
    service.fail(first)
    second = service.start(CITIZEN, CONVERSATION_ID, "Two?", message_id=OTHER_MESSAGE_ID)
    service.complete(second, "Answer to: Two?")

    # The old turn stays failed; its question is a new turn after "Two?", which keeps its message ID
    retried = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)
    assert retried.turn_id not in (first.turn_id, second.turn_id)
    service.complete(retried, "Answer to: One?")

    again = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)
    assert again.replayed_answer == "Answer to: One?"
    questions = [message.content for message in service.restore(CONVERSATION_ID)["messages"] if message.type == "human"]
    assert questions == ["Two?", "One?"]


def test_same_text_with_a_new_message_id_is_a_new_question(service):

    first = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=MESSAGE_ID)
    service.complete(first, "Answer to: One?")

    again = service.start(CITIZEN, CONVERSATION_ID, "One?", message_id=OTHER_MESSAGE_ID)

    assert again.replayed_answer is None
    assert again.turn_id != first.turn_id


def test_checkpoint_after_a_sequential_run_is_current(service):

    first = answered_turn(service, "One?")
    second = service.start(CITIZEN, first.conversation_id, "Two?")
    remember(service, first.conversation_id, second)
    service.complete(second, "Answer to: Two?")

    started = service.start(CITIZEN, first.conversation_id, "Three?")

    assert service.earlier_state(started)["messages"] == []


def test_untagged_checkpoint_is_never_current(service):

    started = service.start(CITIZEN, None, "One?")
    service.fail(started)
    remember(service, started.conversation_id)
    retried = service.start(CITIZEN, started.conversation_id, "One?")

    assert service.earlier_state(retried)["messages"] == []
    assert not is_remembered(service, started.conversation_id)


def test_unreadable_checkpoint_is_deleted_and_restored(service):

    first = answered_turn(service, "One?")
    service.checkpointer.serde = make_serializer(key_id=2, key=bytes(32))
    remember(service, first.conversation_id, first)
    service.checkpointer.serde = make_serializer()
    started = service.start(CITIZEN, first.conversation_id, "Two?")

    messages = service.earlier_state(started)["messages"]

    assert [message.content for message in messages] == ["One?", "Answer to: One?"]
    assert not is_remembered(service, first.conversation_id)


def test_checkpoint_read_failure_is_raised(service):

    first = answered_turn(service, "One?")
    started = service.start(CITIZEN, first.conversation_id, "Two?")
    service.checkpointer.errors["get_tuple"] = RuntimeError("down")

    with pytest.raises(RuntimeError):
        service.earlier_state(started)["messages"]


def test_current_checkpoint_sends_no_context(service):

    first = answered_turn(service, "One?")
    remember(service, first.conversation_id, first)
    started = service.start(CITIZEN, first.conversation_id, "Two?")

    # The checkpoint already holds the context, so none is sent to overwrite it
    assert service.earlier_state(started) == {"messages": []}


def test_restore_gives_the_context_of_the_newest_answered_turn(service):

    first = service.start(CITIZEN, None, "One?")
    service.complete(first, "Answer to: One?", {"active_service": "passport renewal"})
    second = service.start(CITIZEN, first.conversation_id, "Two?")
    service.complete(second, "Answer to: Two?", {"active_service": "passport renewal", "user_intent": "fees"})
    started = service.start(CITIZEN, first.conversation_id, "Three?")

    state = service.earlier_state(started)

    assert state["context"] == {"active_service": "passport renewal", "user_intent": "fees"}


def test_failed_turn_does_not_change_the_restored_context(service):

    first = service.start(CITIZEN, None, "One?")
    service.complete(first, "Answer to: One?", {"active_service": "passport renewal"})
    failed = service.start(CITIZEN, first.conversation_id, "Two?")
    remember(service, first.conversation_id, failed)
    service.fail(failed)
    started = service.start(CITIZEN, first.conversation_id, "Three?")

    state = service.earlier_state(started)

    # The failed run's checkpoint is dropped, and the context comes from the last completed turn
    assert state["context"] == {"active_service": "passport renewal"}
    assert not is_remembered(service, first.conversation_id)


def test_turns_without_a_context_restore_none(service):

    first = answered_turn(service, "One?")
    started = service.start(CITIZEN, first.conversation_id, "Two?")

    assert service.earlier_state(started)["context"] is None


def test_run_metadata_tags_the_checkpoint_with_its_turn(service):

    started = service.start(CITIZEN, None, "One?")

    assert service.run_metadata(started) == {"turn_id": started.turn_id, "attempt": 1}


# Finishing turns

def test_answer_that_cannot_be_saved_deletes_the_checkpoint_and_fails_the_turn(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    remember(service, started.conversation_id, started)
    service.store.errors["complete_turn"] = MemoryUnavailableError("down")

    with pytest.raises(MemoryUnavailableError):
        service.complete(started, "Synthetic answer.")

    assert not is_remembered(service, started.conversation_id)
    assert service.store.statuses(started.conversation_id) == [FAILED]


def test_complete_keeps_only_the_latest_checkpoint(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    remember(service, started.conversation_id)
    remember(service, started.conversation_id, started)

    service.complete(started, "Synthetic answer.")

    assert service.checkpointer.checkpoint_count(started.conversation_id) == 1


def test_compaction_failure_does_not_fail_the_answer(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    service.checkpointer.errors["prune"] = RuntimeError("down")

    service.complete(started, "Synthetic answer.")

    assert service.store.statuses(started.conversation_id) == [COMPLETED]


def test_fail_never_raises(service):

    started = service.start(CITIZEN, None, "Synthetic question?")
    service.store.errors["fail_turn"] = MemoryUnavailableError("down")

    service.fail(started)


# History

def test_turns_page_back_through_the_history(service):

    started = answered_turn(service, "Q1?")
    for number in range(2, 6):
        answered_turn(service, f"Q{number}?", started.conversation_id)

    newest, before = service.turns(CITIZEN, started.conversation_id, None, 2)
    older, oldest_before = service.turns(CITIZEN, started.conversation_id, before, 2)

    assert [turn.question for turn in newest] == ["Q4?", "Q5?"]
    assert [turn.question for turn in older] == ["Q2?", "Q3?"]
    assert oldest_before is not None


def test_history_of_another_citizen_is_not_found(service):

    started = answered_turn(service, "Synthetic question?")

    with pytest.raises(ConversationNotFoundError):
        service.turns(OTHER_CITIZEN, started.conversation_id, None, 20)

    assert service.conversations(OTHER_CITIZEN, 0, 20) == ([], None)


def test_conversations_list_only_the_citizens_own(service):

    mine = answered_turn(service, "Mine?")
    answered_turn(service, "Theirs?", subject=OTHER_CITIZEN)

    summaries, next_offset = service.conversations(CITIZEN, 0, 20)

    assert [summary.id for summary in summaries] == [mine.conversation_id]
    assert summaries[0].title == "Mine?"
    assert next_offset is None


# Deleting

def test_delete_removes_the_turns_and_the_checkpoint(service):

    started = answered_turn(service, "Synthetic question?")
    remember(service, started.conversation_id, started)

    service.delete(CITIZEN, started.conversation_id)

    assert not service.store.owns(CITIZEN, started.conversation_id)
    assert not is_remembered(service, started.conversation_id)


def test_another_citizen_cannot_delete_or_clear_memory(service):

    started = answered_turn(service, "Synthetic question?")
    remember(service, started.conversation_id, started)

    with pytest.raises(ConversationNotFoundError):
        service.delete(OTHER_CITIZEN, started.conversation_id)

    assert service.store.owns(CITIZEN, started.conversation_id)
    assert is_remembered(service, started.conversation_id)


def test_delete_when_memory_cannot_be_deleted_deletes_nothing(service):

    started = answered_turn(service, "Synthetic question?")
    service.checkpointer.errors["delete_thread"] = RuntimeError("down")

    with pytest.raises(RuntimeError):
        service.delete(CITIZEN, started.conversation_id)

    assert service.store.owns(CITIZEN, started.conversation_id)


def test_delete_all_removes_only_the_citizens_conversations(service):

    first = answered_turn(service, "One?")
    second = answered_turn(service, "Two?")
    theirs = answered_turn(service, "Theirs?", subject=OTHER_CITIZEN)
    remember(service, first.conversation_id, first)
    remember(service, theirs.conversation_id, theirs)

    service.delete_all(CITIZEN)

    assert service.conversations(CITIZEN, 0, 20) == ([], None)
    assert not is_remembered(service, first.conversation_id)
    assert not service.store.owns(CITIZEN, second.conversation_id)
    assert service.store.owns(OTHER_CITIZEN, theirs.conversation_id)
    assert is_remembered(service, theirs.conversation_id)


def test_close_closes_the_store(service):

    service.close()

    assert service.store.closed


# Restoring after a summary

def summarized_conversation(service, count, through_index):

    # count answered turns; the newest one's context says the summary covers turns up to through_index
    started = service.start(CITIZEN, None, "Q0?")
    turns = [started]
    service.complete(started, "Answer to: Q0?")
    for number in range(1, count):
        started = service.start(CITIZEN, turns[0].conversation_id, f"Q{number}?")
        turns.append(started)
        context = None
        if number == count - 1:
            context = {"conversation_summary": "Synthetic summary.", "summarized_through_turn_id": turns[through_index].turn_id}
        service.complete(started, f"Answer to: Q{number}?", context)

    return turns


def test_restore_gives_only_the_turns_after_the_summary_and_the_summary():

    service = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY, pending_turns=10)
    turns = summarized_conversation(service, 9, through_index=4)

    state = service.restore(turns[0].conversation_id)

    assert [message.content for message in state["messages"]][::2] == ["Q5?", "Q6?", "Q7?", "Q8?"]
    assert state["context"]["conversation_summary"] == "Synthetic summary."


def test_restored_questions_carry_their_turn_ids():

    service = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY, pending_turns=10)
    turns = summarized_conversation(service, 7, through_index=4)

    messages = service.restore(turns[0].conversation_id)["messages"]

    assert messages[0].id == f"{turns[5].turn_id}:question"
    assert messages[2].id == f"{turns[6].turn_id}:question"


def test_restore_is_bounded_by_the_window_and_the_pending_turns():

    service = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY, pending_turns=3)
    turns = summarized_conversation(service, 12, through_index=1)

    messages = service.restore(turns[0].conversation_id)["messages"]

    assert [message.content for message in messages][::2] == ["Q7?", "Q8?", "Q9?", "Q10?", "Q11?"]


def test_unknown_summarized_turn_restores_the_newest_turns():

    service = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY)
    started = service.start(CITIZEN, None, "Q0?")
    service.complete(started, "Answer to: Q0?")
    second = service.start(CITIZEN, started.conversation_id, "Q1?")
    context = {"conversation_summary": "Synthetic summary.", "summarized_through_turn_id": "11111111-2222-4333-8444-555555555555"}
    service.complete(second, "Answer to: Q1?", context)

    messages = service.restore(started.conversation_id)["messages"]

    assert [message.content for message in messages][::2] == ["Q0?", "Q1?"]


def test_overlapping_run_with_an_older_context_is_a_safe_restore_point():

    # Two questions answered at once: the one saved last started before the summary was made
    service = ConversationService(FakeConversationStore(), FakeCheckpointer(), MAX_TURNS, IN_FLIGHT, REPLAY, pending_turns=10)
    turns = summarized_conversation(service, 8, through_index=4)
    conversation_id = turns[0].conversation_id
    late = service.start(CITIZEN, conversation_id, "Q8?")
    service.complete(late, "Answer to: Q8?", {"active_service": "passport renewal"})

    state = service.restore(conversation_id)

    # The summary is lost, but every turn it covered comes back, so nothing is missing or summarized twice
    assert state["context"] == {"active_service": "passport renewal"}
    assert [message.content for message in state["messages"]][::2] == [f"Q{number}?" for number in range(9)]


# Turns waiting for the summary

def questions_of(grouped):

    # The question of each turn, oldest first
    questions = []
    for turn in grouped:
        questions.append(turn[0].content)

    return questions


def test_unsummarized_turns_are_the_oldest_after_the_summary(service):

    turns = summarized_conversation(service, 12, through_index=4)

    grouped = service.unsummarized_turns(turns[0].conversation_id, turns[4].turn_id, 5)

    assert questions_of(grouped) == ["Q5?", "Q6?", "Q7?", "Q8?", "Q9?"]


def test_unsummarized_turns_from_the_start_when_nothing_is_summarized(service):

    turns = summarized_conversation(service, 8, through_index=0)

    grouped = service.unsummarized_turns(turns[0].conversation_id, None, 5)

    assert questions_of(grouped) == ["Q0?", "Q1?", "Q2?", "Q3?", "Q4?"]


def test_unsummarized_turns_carry_their_turn_ids(service):

    turns = summarized_conversation(service, 3, through_index=0)

    grouped = service.unsummarized_turns(turns[0].conversation_id, None, 5)

    # Each turn is its question, named after the turn, and its answer, as memory holds them
    assert len(grouped) == 3
    assert grouped[1][0].id == f"{turns[1].turn_id}:question"
    assert [message.content for message in grouped[1]] == ["Q1?", "Answer to: Q1?"]


def test_unsummarized_turns_skip_failed_turns(service):

    first = answered_turn(service, "Q0?")
    conversation_id = first.conversation_id
    failed = service.start(CITIZEN, conversation_id, "Failed?")
    service.fail(failed)
    answered_turn(service, "Q1?", conversation_id)

    grouped = service.unsummarized_turns(conversation_id, None, 5)

    assert questions_of(grouped) == ["Q0?", "Q1?"]


def test_unsummarized_turns_raise_when_the_store_is_down(service):

    turns = summarized_conversation(service, 3, through_index=0)
    service.store.errors["oldest_turns"] = MemoryUnavailableError("down")

    with pytest.raises(MemoryUnavailableError):
        service.unsummarized_turns(turns[0].conversation_id, None, 5)
