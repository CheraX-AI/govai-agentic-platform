"""Chooses which messages memory keeps: the last answered turns, with no failures or repeats, and
which ones a summary covers.
"""

from govai_privacy import mask_text
from langchain_core.messages import AIMessage, HumanMessage

from app.llm.safety import suspicious_text

# Memory holds at most 30 turns (20, plus 10 waiting for their summary), so all of them fit; each is
# shortened

HISTORY_MESSAGES = 60
HISTORY_MESSAGE_CHARS = 1000

# Older turns are summarized five at a time, so the model is not called after every message

SUMMARY_BATCH_TURNS = 5

# Turns kept beyond the window while their summary keeps failing; bounds memory if the summarizer is
# down

SUMMARY_PENDING_TURNS = 2 * SUMMARY_BATCH_TURNS

# A question's message ID is its turn ID plus this, so memory knows which stored turns it holds

QUESTION_ID_SUFFIX = ":question"


# Public functions


def messages_to_forget(messages, max_turns, answered, pending_turns=0):
    """Return the messages to remove so memory holds at most max_turns + pending_turns answered
    turns.

    A turn is a citizen message and the replies after it. The newest turn is
    forgotten when it was not answered, so a retry starts clean; an older turn
    with no reply (a run that crashed) is always forgotten; when the newest
    question repeats the one before it, the older copy is forgotten. pending_turns
    keeps older turns that still wait for their summary.
    """

    kept, forget = split_kept(messages, answered)

    # Drop the oldest turns beyond the limit

    while len(kept) > max_turns + pending_turns:
        forget.extend(kept.pop(0))

    return forget


def turns_to_summarize(messages, max_turns):
    """The oldest SUMMARY_BATCH_TURNS turns once that many are beyond max_turns, each a list of
    messages; else [].

    Called after an answer, so the newest turn counts as answered. A batch whose
    last turn has no turn ID (a checkpoint from before turn IDs) is not summarized,
    as a restore could not tell where its summary ends; it is trimmed as before.
    """

    kept, _ = split_kept(messages, answered=True)

    # Wait for a whole batch beyond the window

    if len(kept) - max_turns < SUMMARY_BATCH_TURNS:
        return []

    batch = kept[:SUMMARY_BATCH_TURNS]
    if turn_id_of(batch[-1]) is None:
        return []

    return batch


def earlier_messages(messages):
    """The messages before the newest citizen message: the conversation so far."""

    # Walk back to the newest citizen message

    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            history = list(messages[:index])
            return history

    history = []

    return history


def question_message(question, turn_id=None):
    """The citizen's question as a chat message, named after its turn when the turn is known."""

    message_id = f"{turn_id}{QUESTION_ID_SUFFIX}" if turn_id else None
    message = HumanMessage(content=question, id=message_id)

    return message


def turn_id_of(turn):
    """The turn ID in the ID of a turn's question message; None when it was made without one."""

    message_id = turn[0].id or ""
    turn_id = (
        message_id[: -len(QUESTION_ID_SUFFIX)]
        if message_id.endswith(QUESTION_ID_SUFFIX)
        else None
    )

    return turn_id


def window_turn_ids(messages, max_turns):
    """The turn IDs of the newest max_turns answered turns, the ones the model still sees."""

    kept, _ = split_kept(messages, answered=True)
    turn_ids = set()
    for turn in kept[-max_turns:]:
        turn_ids.add(turn_id_of(turn))

    return turn_ids


def messages_through(messages, turn_id):
    """The messages of every turn up to and including turn_id; none when that turn is not in
    memory.
    """

    # A summary of turns memory already trimmed removes nothing

    through = []
    for turn in split_turns(messages):
        through.extend(turn)
        if turn_id_of(turn) == turn_id:
            return through

    return []


def turns_to_messages(turns):
    """Stored turns as chat messages, oldest first: each question followed by its answer."""

    messages = []
    for turn in turns:
        messages.append(question_message(turn.question, turn.turn_id))
        messages.append(AIMessage(content=turn.answer))

    return messages


# Helper functions


def split_kept(messages, answered):

    # The answered turns memory may keep, oldest first, and the messages to forget in any case

    turns = split_turns(messages)
    forget = []

    # The newest turn failed or was not a question: keep nothing of it

    if not answered and turns:
        forget.extend(turns.pop())

    # Older turns without a reply belong to runs that never finished

    kept = []
    for turn in turns:
        if is_answered(turn):
            kept.append(turn)
        else:
            forget.extend(turn)

    # A retry of the last question (e.g. core-service could not save the answer) is kept once

    if len(kept) >= 2 and question_text(kept[-1]) == question_text(kept[-2]):
        forget.extend(kept.pop(-2))

    return kept, forget


def recent_history(
    history, max_messages=HISTORY_MESSAGES, max_chars=HISTORY_MESSAGE_CHARS
):
    """The last messages as plain citizen and assistant turns, each shortened."""

    turns = []
    for message in list(history)[-max_messages:]:
        # Shared by router, rewriting and small talk. History supplies citizen
        # and assistant data only, never system/tool authority or original PII.

        if not isinstance(message, (HumanMessage, AIMessage)):
            continue
        if suspicious_text(str(message.text), allow_explanation=True):
            continue
        text = " ".join(mask_text(str(message.text)).split())[:max_chars]
        if isinstance(message, HumanMessage):
            turns.append(HumanMessage(content=text))
        else:
            turns.append(AIMessage(content=text))

    return turns


def history_transcript(
    history, max_messages=HISTORY_MESSAGES, max_chars=HISTORY_MESSAGE_CHARS
):
    """Format recent chat as citizen/assistant lines; return "(none)" for empty history."""

    # Shorten the history the same way as for chat prompts

    lines = []
    for message in recent_history(history, max_messages, max_chars):
        speaker = "Citizen" if isinstance(message, HumanMessage) else "Assistant"
        lines.append(f"{speaker}: {message.content}")

    transcript = "\n".join(lines) if lines else "(none)"

    return transcript


def split_turns(messages):

    # Start a new turn at each citizen message; anything before the first one is its own turn

    turns = []
    for message in messages:
        if isinstance(message, HumanMessage) or not turns:
            turns.append([message])
        else:
            turns[-1].append(message)

    return turns


def is_answered(turn):

    # A citizen message followed by at least one assistant reply

    answered = isinstance(turn[0], HumanMessage) and any(
        isinstance(message, AIMessage) for message in turn[1:]
    )

    return answered


def question_text(turn):

    # The citizen's words, with spacing normalised

    question = " ".join(str(turn[0].text).split())

    return question
