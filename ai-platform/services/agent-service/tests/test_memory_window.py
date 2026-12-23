"""Tests for app/memory/window.py: which messages memory keeps."""

from langchain_core.messages import AIMessage, HumanMessage

from app.memory.window import (
    SUMMARY_BATCH_TURNS,
    earlier_messages,
    history_transcript,
    messages_through,
    messages_to_forget,
    question_message,
    recent_history,
    turn_id_of,
    turns_to_messages,
    turns_to_summarize,
    window_turn_ids,
)

# Helpers


def turn(question, answer=None):

    # A citizen message and, when given, the assistant's reply

    messages = [HumanMessage(content=question, id=f"q-{question}-{answer}")]
    if answer is not None:
        messages.append(AIMessage(content=answer, id=f"a-{question}-{answer}"))

    return messages


def chat(*turns):

    # Join turns into one message list

    messages = []
    for messages_of_turn in turns:
        messages.extend(messages_of_turn)

    return messages


def ids(messages):

    # Message IDs, to compare what is forgotten

    found = []
    for message in messages:
        found.append(message.id)

    return found


# Forgetting


def test_answered_turns_within_the_limit_are_kept():

    messages = chat(turn("One?", "1"), turn("Two?", "2"))

    assert messages_to_forget(messages, max_turns=6, answered=True) == []


def test_oldest_turns_beyond_the_limit_are_forgotten():

    messages = chat(turn("One?", "1"), turn("Two?", "2"), turn("Three?", "3"))

    forget = messages_to_forget(messages, max_turns=2, answered=True)

    assert ids(forget) == ids(turn("One?", "1"))


def test_failed_newest_turn_is_forgotten():

    messages = chat(turn("One?", "1"), turn("Two?", "unavailable"))

    forget = messages_to_forget(messages, max_turns=6, answered=False)

    assert ids(forget) == ids(turn("Two?", "unavailable"))


def test_unanswered_older_turn_is_forgotten():

    # A run that crashed left a question without a reply

    messages = chat(turn("Lost?"), turn("Two?", "2"))

    forget = messages_to_forget(messages, max_turns=6, answered=True)

    assert ids(forget) == ids(turn("Lost?"))


def test_repeated_question_is_kept_once():

    # core-service retried a question the agent had already answered

    messages = chat(
        turn("One?", "1"), turn("Same  question?", "a"), turn("Same question?", "b")
    )

    forget = messages_to_forget(messages, max_turns=6, answered=True)

    assert ids(forget) == ids(turn("Same  question?", "a"))


def test_question_asked_again_later_is_not_a_repeat():

    messages = chat(turn("Same?", "a"), turn("Other?", "b"), turn("Same?", "c"))

    assert messages_to_forget(messages, max_turns=6, answered=True) == []


def test_assistant_message_before_any_question_is_forgotten():

    messages = [AIMessage(content="Hello", id="hello")] + turn("One?", "1")

    forget = messages_to_forget(messages, max_turns=6, answered=True)

    assert ids(forget) == ["hello"]


def test_empty_chat_forgets_nothing():

    assert messages_to_forget([], max_turns=6, answered=False) == []


# Earlier messages


def test_earlier_messages_are_those_before_the_newest_question():

    messages = chat(turn("One?", "1"), turn("Two?"))

    assert ids(earlier_messages(messages)) == ids(turn("One?", "1"))


def test_first_question_has_no_earlier_messages():

    assert earlier_messages(turn("One?")) == []
    assert earlier_messages([]) == []


# Recent history


def test_only_the_last_60_messages_are_kept_and_each_is_shortened():

    history = [HumanMessage(content=f"Question {number}?") for number in range(70)]
    history[-1] = HumanMessage(content="x" * 5000)

    turns = recent_history(history)

    assert len(turns) == 60
    assert turns[0].content == "Question 10?"
    assert len(turns[-1].content) == 1000


def test_recent_history_limits_can_be_smaller():

    history = [
        HumanMessage(content="One?"),
        AIMessage(content="A long   answer\nhere"),
        HumanMessage(content="Two?"),
    ]

    turns = recent_history(history, max_messages=2, max_chars=6)

    assert [type(message) for message in turns] == [AIMessage, HumanMessage]
    assert [message.content for message in turns] == ["A long", "Two?"]


def test_transcript_names_each_speaker():

    history = [
        HumanMessage(content="How do I register?"),
        AIMessage(content="Online or in person?"),
    ]

    assert (
        history_transcript(history)
        == "Citizen: How do I register?\nAssistant: Online or in person?"
    )


def test_empty_transcript_says_none():

    assert history_transcript([]) == "(none)"


# Restored turns


class StoredTurn:
    def __init__(self, question, answer, turn_id):

        self.question = question
        self.answer = answer
        self.turn_id = turn_id


def test_stored_turns_become_question_answer_pairs_oldest_first():

    messages = turns_to_messages(
        [StoredTurn("One?", "1", "t1"), StoredTurn("Two?", "2", "t2")]
    )

    assert [type(message) for message in messages] == [
        HumanMessage,
        AIMessage,
        HumanMessage,
        AIMessage,
    ]
    assert [message.content for message in messages] == ["One?", "1", "Two?", "2"]
    assert turn_id_of(messages[:2]) == "t1"
    assert turn_id_of(messages[2:]) == "t2"


# Turn IDs


def test_question_message_carries_its_turn_id():

    assert turn_id_of([question_message("One?", "t1")]) == "t1"


def test_message_without_a_turn_id_has_none():

    assert turn_id_of([question_message("One?")]) is None
    assert turn_id_of([HumanMessage(content="One?", id="some-other-id")]) is None


# Waiting for a summary


def numbered_turns(count):

    # Answered turns whose questions carry turn IDs t0, t1, ...

    messages = []
    for number in range(count):
        messages.append(question_message(f"Question {number}?", f"t{number}"))
        messages.append(AIMessage(content=f"Answer {number}", id=f"a{number}"))

    return messages


def test_pending_turns_are_kept_beyond_the_window():

    messages = numbered_turns(8)

    assert (
        messages_to_forget(messages, max_turns=2, answered=True, pending_turns=6) == []
    )
    assert ids(
        messages_to_forget(messages, max_turns=2, answered=True, pending_turns=5)
    ) == ["t0:question", "a0"]


def test_failed_newest_turn_is_forgotten_even_with_pending_turns():

    messages = numbered_turns(3) + turn("Failed?", "unavailable")

    forget = messages_to_forget(messages, max_turns=2, answered=False, pending_turns=10)

    assert ids(forget) == ids(turn("Failed?", "unavailable"))


# Choosing the batch to summarize


def test_no_batch_until_a_whole_batch_is_beyond_the_window():

    assert (
        turns_to_summarize(numbered_turns(2 + SUMMARY_BATCH_TURNS - 1), max_turns=2)
        == []
    )


def test_batch_is_the_oldest_turns_beyond_the_window():

    batch = turns_to_summarize(numbered_turns(2 + SUMMARY_BATCH_TURNS), max_turns=2)

    assert len(batch) == SUMMARY_BATCH_TURNS
    assert turn_id_of(batch[0]) == "t0"
    assert turn_id_of(batch[-1]) == f"t{SUMMARY_BATCH_TURNS - 1}"


def test_batch_skips_unanswered_turns():

    messages = turn("Lost?") + numbered_turns(2 + SUMMARY_BATCH_TURNS)

    batch = turns_to_summarize(messages, max_turns=2)

    assert turn_id_of(batch[0]) == "t0"


def test_batch_ending_in_a_turn_without_an_id_is_not_summarized():

    # A checkpoint from before turn IDs: a restore could not tell where the summary ends

    old_turns = []
    for number in range(SUMMARY_BATCH_TURNS):
        old_turns.append(turn(f"Old {number}?", "a"))
    messages = chat(*old_turns) + numbered_turns(2)

    assert turns_to_summarize(messages, max_turns=2) == []


def test_no_stored_turns_give_no_messages():

    assert turns_to_messages([]) == []


# The window and the summarized turns


def test_window_turn_ids_are_the_newest_answered_turns():

    # An earlier turn that was never answered is not counted

    messages = turn("Lost?") + numbered_turns(5)

    assert window_turn_ids(messages, max_turns=2) == {"t3", "t4"}


def test_window_turn_ids_of_a_short_chat_are_every_turn():

    assert window_turn_ids(numbered_turns(1), max_turns=2) == {"t0"}
    assert window_turn_ids([], max_turns=2) == set()


def test_messages_through_gives_every_turn_up_to_the_turn():

    messages = numbered_turns(4)

    assert ids(messages_through(messages, "t1")) == [
        "t0:question",
        "a0",
        "t1:question",
        "a1",
    ]


def test_messages_through_unknown_turn_gives_nothing():

    # A summary of turns memory already trimmed removes nothing

    assert messages_through(numbered_turns(4), "t9") == []
    assert messages_through(numbered_turns(4), None) == []
