"""Tests for app/conversations/rules.py: one question at a time, retries, replays and titles."""

import pytest

from app.conversations.models import (
    COMPLETED,
    FAILED,
    PENDING,
    START_BUSY,
    START_NEW,
    START_REOPEN,
    START_REPLAY,
    LastTurn,
)
from app.conversations.rules import TITLE_LENGTH, decide_start, same_question, title_of

REPLAY_SECONDS = 600


def last(status, question="Synthetic question?", answer=None, age=None, turn_id="t1"):

    turn = LastTurn(turn_id=turn_id, status=status, question=question, answer=answer, answer_age_seconds=age)

    return turn


# Deciding

def test_first_question_is_new():

    assert decide_start(None, "Synthetic question?", REPLAY_SECONDS) == START_NEW


def test_different_question_after_an_answered_or_failed_one_is_new():

    for status in (FAILED, COMPLETED):
        assert decide_start(last(status, answer="A", age=1), "Another question?", REPLAY_SECONDS) == START_NEW


def test_different_question_while_one_is_answered_is_busy():

    assert decide_start(last(PENDING), "Another question?", REPLAY_SECONDS) == START_BUSY


def test_same_question_still_pending_is_busy():

    assert decide_start(last(PENDING), "Synthetic question?", REPLAY_SECONDS) == START_BUSY


def test_same_question_after_a_failure_reopens_the_turn():

    assert decide_start(last(FAILED), "Synthetic  question?", REPLAY_SECONDS) == START_REOPEN


@pytest.mark.parametrize("age, expected", [(0, START_REPLAY), (REPLAY_SECONDS, START_REPLAY), (REPLAY_SECONDS + 1, START_NEW)])
def test_quick_repeat_of_an_answer_replays_and_a_later_one_is_new(age, expected):

    assert decide_start(last(COMPLETED, answer="Stored answer.", age=age), "Synthetic question?", REPLAY_SECONDS) == expected


def test_replay_window_of_zero_never_replays_an_older_answer():

    assert decide_start(last(COMPLETED, answer="Stored answer.", age=1), "Synthetic question?", 0) == START_NEW


def test_unreadable_last_question_counts_as_different():

    assert decide_start(last(FAILED, question=None), "Synthetic question?", REPLAY_SECONDS) == START_NEW


# Retries named by the app's message ID

def test_retry_of_an_answered_message_replays_it_at_any_age():

    same = last(COMPLETED, answer="Stored answer.", age=86400, turn_id="t0")

    assert decide_start(last(COMPLETED, answer="Later.", age=1), "Synthetic question?", 0, same) == START_REPLAY


def test_retry_of_an_answered_message_with_an_unreadable_answer_is_asked_again():

    assert decide_start(None, "Synthetic question?", REPLAY_SECONDS, last(COMPLETED, answer=None)) == START_NEW


def test_retry_of_a_running_message_is_busy():

    running = last(PENDING)

    assert decide_start(running, "Synthetic question?", REPLAY_SECONDS, running) == START_BUSY


def test_retry_of_a_failed_message_reopens_it_whatever_its_text():

    failed = last(FAILED)

    assert decide_start(failed, "Retyped question?", REPLAY_SECONDS, failed) == START_REOPEN


def test_new_message_id_with_the_same_words_is_a_new_question():

    answered = last(COMPLETED, answer="Stored answer.", age=1)

    assert decide_start(answered, "Synthetic question?", REPLAY_SECONDS, named=True) == START_NEW
    assert decide_start(last(FAILED), "Synthetic question?", REPLAY_SECONDS, named=True) == START_NEW


def test_retry_of_an_older_failed_message_is_a_new_turn_at_the_end():

    # Reopening it would put its answer before the later question in memory
    newer = last(COMPLETED, answer="Later.", age=1, turn_id="t2")

    assert decide_start(newer, "Synthetic question?", REPLAY_SECONDS, last(FAILED), named=True) == START_NEW


def test_retry_of_a_failed_message_waits_while_another_question_runs():

    assert decide_start(last(PENDING, turn_id="t2"), "Synthetic question?", REPLAY_SECONDS, last(FAILED)) == START_BUSY


# Text

def test_same_question_ignores_spacing_only():

    assert same_question("What  is\nthe fee?", " What is the fee? ")
    assert not same_question("What is the fee?", "what is the fee?")


def test_title_is_the_first_question_shortened():

    assert title_of("  Passport   renewal fee?  ") == "Passport renewal fee?"
    assert len(title_of("x" * 500)) == TITLE_LENGTH
    assert title_of(" \n ") is None
