"""LLM errors and helpers to summarise them."""

MAX_ERROR_MESSAGE_LENGTH = 200


# Errors


class LLMError(Exception):
    """Base class for LLM errors."""


class LLMConfigError(LLMError):
    """The LLM settings are missing or invalid, or the client could not be created."""


class LLMAuthError(LLMError):
    """The LLM provider rejected the API key."""


class LLMTimeoutError(LLMError):
    """The LLM provider did not answer within the timeout."""


class LLMUnavailableError(LLMError):
    """The LLM provider is not reachable, is rate limiting, or had a server error."""


class LLMRequestError(LLMError):
    """The LLM provider rejected the request, e.g. an unknown model or the content filter."""


class UnsafeOutputError(LLMRequestError):
    """Generated content was rejected; its text must never enter the error message."""


# Public functions


def error_summary(error):
    """Classify failures without copying provider text, including its first line."""

    # Even a shortened first line can echo an entire personal identifier or token.
    # Keep the diagnostic category, never the external error body.

    return type(error).__name__[:MAX_ERROR_MESSAGE_LENGTH]


def format_validation_error(error):
    """Turn a Pydantic error into one line of field names and reasons."""

    # Show the field and the reason, but never the input value (it may be the API key)

    messages = []
    for detail in error.errors():

        # Join the field path, e.g. "LLM_TEMPERATURE"

        parts = []
        for part in detail["loc"]:
            parts.append(str(part))
        field = ".".join(parts) or "settings"

        messages.append(f"{field}: {detail['msg']}")

    # Put every problem on one line

    message = "; ".join(messages)

    return message
