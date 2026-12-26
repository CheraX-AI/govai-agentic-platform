"""Tests for app/embeddings/exceptions.py: classifying embedding API errors."""

import pytest
from pydantic import ValidationError

from app.embeddings.config import EmbeddingSettings
from app.embeddings.exceptions import (
    MAX_ERROR_MESSAGE_LENGTH,
    format_validation_error,
    get_status_code,
    is_auth_error,
    is_retryable,
    retry_after_seconds,
    short_message,
)
from tests.helpers import TEST_ENDPOINT, connection_error, status_error

# Status codes


@pytest.mark.parametrize(
    "error, expected_status",
    [
        (status_error(401), 401),
        (status_error(503), 503),
        (connection_error(), None),
        (Exception("Error code: 401"), None),
        (TimeoutError("read timed out"), None),
    ],
)
def test_get_status_code_reads_the_openai_error(error, expected_status):

    # Only an openai.APIStatusError carries a status; the message text is never parsed

    status_code = get_status_code(error)

    assert status_code == expected_status


@pytest.mark.parametrize(
    "status_code, expected",
    [(401, True), (403, True), (400, False), (429, False), (None, False)],
)
def test_is_auth_error(status_code, expected):
    assert is_auth_error(status_code) is expected


# Retry decisions


@pytest.mark.parametrize("status_code", [408, 429, 500, 503, 599])
def test_temporary_status_codes_are_retryable(status_code):
    assert is_retryable(status_code) is True


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422])
def test_client_status_codes_are_not_retryable(status_code):
    assert is_retryable(status_code) is False


@pytest.mark.parametrize(
    "error",
    [
        connection_error(),
        TimeoutError("read timed out"),
        ConnectionError("connection reset"),
    ],
)
def test_network_errors_without_status_are_retryable(error):
    assert is_retryable(None, error) is True


@pytest.mark.parametrize(
    "error", [ValueError("unexpected response"), Exception("unknown"), None]
)
def test_other_errors_without_status_are_not_retryable(error):
    assert is_retryable(None, error) is False


# Retry-After


@pytest.mark.parametrize(
    "error, expected_seconds",
    [
        (status_error(429, headers={"Retry-After": "7"}), 7.0),
        (status_error(429, headers={"Retry-After": "0.5"}), 0.5),
        (status_error(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), None),
        (status_error(429, headers={"Retry-After": "-3"}), None),
        (status_error(429, headers={"Retry-After": "nan"}), None),
        (status_error(429), None),
        (connection_error(), None),
        (TimeoutError("read timed out"), None),
    ],
)
def test_retry_after_is_read_only_as_seconds(error, expected_seconds):

    # Only a plain number of seconds is used; anything else falls back to the backoff
    assert retry_after_seconds(error) == expected_seconds


# Error messages


def test_format_validation_error_hides_input_values():

    # Pydantic errors include the rejected input; the formatted message must not

    with pytest.raises(ValidationError) as error:
        EmbeddingSettings(
            endpoint=TEST_ENDPOINT.replace("https", "http"),
            api_key="sk-secret-value-123456",
            model="test-model",
            dimensions=8,
            batch_size=0,
            max_retries=1,
            retry_delay_seconds=0,
        )

    message = format_validation_error(error.value)

    assert "endpoint" in message
    assert "batch_size" in message
    assert "sk-secret-value-123456" not in message
    assert "http://" not in message


def test_short_message_joins_lines():

    # Multi-line provider errors become one line

    message = short_message(status_error(400, "detail: too long"))

    assert message == "[400] APIStatusError: embedding operation failed"
    assert "detail" not in message


def test_short_message_is_cut_to_the_limit():

    message = short_message(Exception("x" * 1000))

    assert len(message) <= MAX_ERROR_MESSAGE_LENGTH
    assert "x" * 20 not in message
