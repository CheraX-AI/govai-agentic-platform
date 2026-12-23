"""Cleans and checks a citizen message before any agent handles it."""

# The longest message, the same as the knowledge service's

MAX_QUESTION_LENGTH = 1000

# The shortest message the knowledge service can search; shorter ones, such as "hi", skip the search

MIN_SEARCH_LENGTH = 3

# Replies for messages that cannot be answered

EMPTY_QUESTION_REPLY = "Please type a question."
LONG_QUESTION_REPLY = (
    f"Please shorten your question to at most {MAX_QUESTION_LENGTH} characters."
)


# Errors


class InvalidQuestionError(ValueError):
    """The question is empty or too long. The message can be shown to the citizen."""


# Public functions


def clean_question(question):
    """Join runs of spaces and line breaks, then check the length."""

    # Normalise the whitespace, so a question of only spaces counts as empty

    question = " ".join(str(question).split())

    # Check the length of the cleaned question

    if not question:
        raise InvalidQuestionError(EMPTY_QUESTION_REPLY)
    if len(question) > MAX_QUESTION_LENGTH:
        raise InvalidQuestionError(LONG_QUESTION_REPLY)

    return question
