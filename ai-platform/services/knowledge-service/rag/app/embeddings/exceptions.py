"""Embedding errors and the helpers that classify embedding API failures."""

import openai

MAX_ERROR_MESSAGE_LENGTH = 300

# 408 timeout, 429 rate limit, and 5xx server errors can succeed on a later attempt

RETRYABLE_STATUS_CODES = {408, 429}
AUTH_STATUS_CODES = {401, 403}
RATE_LIMIT_STATUS_CODE = 429

# A dropped connection or a timeout (openai.APITimeoutError is an APIConnectionError)

NETWORK_ERRORS = (openai.APIConnectionError, TimeoutError, ConnectionError)


# Errors


class EmbeddingError(Exception):
    """Base class for embedding errors."""

    def __init__(self, message="", *, status_code=None):
        super().__init__(message)

        # Preserve only a structured HTTP status when wrapping a provider error.
        # Never recover it by parsing text that can contain citizen information.

        self.status_code = status_code


class EmbeddingConfigError(EmbeddingError):
    """The embedding settings are missing or invalid."""


class InvalidChunkError(EmbeddingError):
    """Invalid document chunks, such as duplicate IDs or unsupported metadata."""


class InvalidEmbeddingError(EmbeddingError):
    """The embedding model returned vectors that cannot be stored."""


class EmbeddingAuthError(EmbeddingError):
    """The provider rejected the credentials, so no further batch can succeed."""


class EmbeddingRateLimitError(EmbeddingError):
    """Still rate limited after every retry, e.g. the free daily allowance is used up."""


# Public functions


def get_status_code(error):
    """Read the HTTP status code from an API error, or None when it has none."""

    # openai.APIStatusError carries the status; a timeout or dropped connection has none

    status_code = getattr(error, "status_code", None)
    if not isinstance(status_code, int):
        return None

    return status_code


def is_auth_error(status_code):

    # 401 and 403 mean the provider rejected the API key

    auth_error = status_code in AUTH_STATUS_CODES

    return auth_error


def retry_after_seconds(error):
    """Read a Retry-After header given in seconds, or None when there is none."""

    # Only an API status error carries the HTTP response and its headers
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None

    # An HTTP-date or any other value is ignored, and the normal backoff is used
    try:
        seconds = float(headers.get("retry-after", ""))

    except (TypeError, ValueError):
        return None

    if not 0 <= seconds < float("inf"):
        return None

    return seconds


def is_retryable(status_code, error=None):
    """Decide whether a failed request is worth sending again."""

    # With a status code: retry timeouts, rate limits, and server errors

    if status_code is not None:
        retryable = status_code in RETRYABLE_STATUS_CODES or 500 <= status_code <= 599
        return retryable

    # Without a status code there is nothing to judge by

    if error is None:
        return False

    # Only network errors are retried; anything else would fail the same way again

    retryable = isinstance(error, NETWORK_ERRORS)

    return retryable


def format_validation_error(error):
    """Turn a Pydantic error into one line of field names and reasons."""

    # Show the field and the reason, but never the input value (it may be the API key)

    messages = []
    for detail in error.errors():

        # Join the field path, e.g. "records.0.embedding"

        parts = []
        for part in detail["loc"]:
            parts.append(str(part))
        field = ".".join(parts) or "settings"

        messages.append(f"{field}: {detail['msg']}")

    # Put every problem on one line

    message = "; ".join(messages)

    return message


def short_message(error):
    """Keep a status/category, never echoed request text or provider secrets."""
    status = get_status_code(error)
    prefix = f"[{status}] " if status is not None else ""
    return f"{prefix}{type(error).__name__}: embedding operation failed"
