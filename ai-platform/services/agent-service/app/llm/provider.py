"""Creates the Azure OpenAI chat model and sends messages to it."""

import logging
import time

import openai
from govai_privacy import MaskingError, mask_text
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict

from app.llm.config import ENV_FILE, LLMSettings, load_llm_settings
from app.llm.exceptions import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMRequestError,
    LLMTimeoutError,
    LLMUnavailableError,
    UnsafeOutputError,
    error_summary,
)
from app.llm.privacy import prepare_config, prepare_messages
from app.llm.safety import checked_output

logger = logging.getLogger(__name__)

# One retry for a dropped connection or a 429/5xx, made by invoke_llm_in_time only when time is left

MAX_RETRIES = 1

# The client itself never retries, so no retry can run past the request's deadline

CLIENT_RETRIES = 0

# A retry needs at least this many seconds to be worth sending, after a short pause

RETRY_MIN_SECONDS = 6
RETRY_DELAY_SECONDS = 0.5

AUTH_STATUS_CODES = {401, 403}
TIMEOUT_STATUS_CODES = {408, 504}
RATE_LIMIT_STATUS_CODE = 429
NOT_FOUND_STATUS_CODE = 404
CONTENT_FILTER = "content_filter"


# Models


class LLMProvider(BaseModel):
    """A chat model together with the settings used to create it."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    chat_model: BaseChatModel
    settings: LLMSettings


# Public functions


def create_llm_provider(settings):
    """Create the Azure OpenAI chat client from the settings. No API call is made."""

    try:

        # The Azure v1 endpoint speaks the OpenAI API, so no api-version is needed

        chat_model = ChatOpenAI(
            model=settings.model,
            base_url=settings.endpoint,
            api_key=settings.api_key,
            temperature=settings.temperature,
            max_tokens=settings.max_tokens,
            timeout=settings.timeout_seconds,
            max_retries=CLIENT_RETRIES,

            # Chat Completions, which reports when the content filter cut an answer

            use_responses_api=False,
        )

    except Exception as error:  # noqa: BLE001

        # Translate third-party failures without exposing their private bodies.

        raise LLMConfigError(f"LLM client could not be created: {error_summary(error)}") from None

    # Keep the client together with its settings

    provider = LLMProvider(chat_model=chat_model, settings=settings)

    return provider


def load_llm_provider(env_file=ENV_FILE):
    """Read the LLM settings from .env and create the provider."""

    # Read and check the settings

    settings = load_llm_settings(env_file=env_file)

    # Create the Azure OpenAI client

    provider = create_llm_provider(settings)

    return provider


def invoke_llm(provider, messages, config=None, timeout=None):
    """Send chat messages to the model once and return the answer text.

    config is the LangChain run config, e.g. the LangSmith run name, tags, and
    metadata from build_trace_config(). timeout replaces the client's timeout for
    this call. Every failure raises an LLMError subclass.
    """

    # A timeout of zero or less means the request has no time left

    if timeout is not None and timeout <= 0:
        raise LLMTimeoutError("No time left to ask Azure OpenAI")

    try:

        # Send the messages to Azure OpenAI; the timeout is passed on to this one request

        options = {"timeout": timeout} if timeout is not None else {}
        reply = provider.chat_model.invoke(
            prepare_messages(messages), config=prepare_config(config), **options
        )

    except Exception as error:  # noqa: BLE001

        # Translate third-party failures without exposing their private bodies.

        raise to_llm_error(error) from None

    # Azure's content filter can stop an answer part way; a partial answer is not shown

    if reply.response_metadata.get("finish_reason") == CONTENT_FILTER:
        raise LLMRequestError("Azure OpenAI content filter blocked the answer")

    # An empty answer cannot be shown to a citizen

    answer = str(reply.text).strip()
    if not answer:
        raise LLMError("The model returned an empty answer")
    check_reply_metadata(reply)
    check_completion(provider, reply.response_metadata.get("finish_reason") == "stop")
    checked_output(answer)

    # Log the outcome without the question or answer text, which may hold personal details

    logger.info(
        "llm answer generated",
        extra={"model": provider.settings.model, "answer_length": len(answer)},
    )

    return answer


def invoke_llm_in_time(provider, messages, seconds_left, config=None):
    """Ask the model within the time seconds_left() still allows, retrying a dropped connection,
    429 or 5xx once.

    seconds_left is called before each attempt, so a retry is made only when at least
    RETRY_MIN_SECONDS are left; otherwise the first error is raised.
    """

    retries = 0
    while True:
        timeout = min(provider.settings.timeout_seconds, seconds_left())

        try:
            answer = invoke_llm(provider, messages, config=config, timeout=timeout)
            return answer

        except LLMUnavailableError:

            # A timeout is not retried: a second try would have even less time

            retries += 1
            if retries > MAX_RETRIES or seconds_left() < RETRY_MIN_SECONDS + RETRY_DELAY_SECONDS:
                raise

        time.sleep(RETRY_DELAY_SECONDS)


def stream_llm(provider, messages, on_text, config=None):
    """Consume model chunks without changing the prompt or non-streaming path."""
    iterator = None
    text = ""
    completed = False
    try:
        iterator = provider.chat_model.stream(
            prepare_messages(messages), config=prepare_config(config)
        )
        for chunk in iterator:
            check_reply_metadata(chunk)
            completed = completed or (
                (getattr(chunk, "response_metadata", {}) or {}).get("finish_reason") == "stop"
            )
            value = str(chunk.text)
            if not value:
                continue
            text += value
            if len(text.encode("utf-8")) > 32768:
                raise LLMError("The model answer exceeded the response limit")
        check_completion(provider, completed)

        # Do not publish a prefix that a later chunk can make unsafe. Validate
        # once the provider has finished, then release one bounded text value.

        if not text.strip():
            raise LLMError("The model returned an empty answer")
        on_text(checked_output(text.strip()))
    except Exception as error:  # noqa: BLE001

        # Translate third-party failures without exposing their private bodies.

        raise to_llm_error(error) from None
    finally:
        close = getattr(iterator, "close", None)
        if close:
            close()
    if not text.strip():
        raise LLMError("The model returned an empty answer")
    return text.strip()


def check_completion(provider, completed):
    """The deployed SDK must explicitly finish; a bare EOF is not an answer."""
    if isinstance(provider.chat_model, ChatOpenAI) and not completed:
        raise UnsafeOutputError("Output safety check rejected the response")


def check_reply_metadata(reply):
    """Refuse truncated, filtered or executable responses before releasing text."""
    metadata = getattr(reply, "response_metadata", {}) or {}
    if metadata.get("finish_reason") in (CONTENT_FILTER, "length"):
        raise UnsafeOutputError("Output safety check rejected the response")
    if getattr(reply, "tool_calls", None) or getattr(reply, "tool_call_chunks", None):
        raise UnsafeOutputError("Output safety check rejected the response")
    extra = getattr(reply, "additional_kwargs", {}) or {}
    if extra.get("function_call") or extra.get("tool_calls"):
        raise UnsafeOutputError("Output safety check rejected the response")


def to_llm_error(error):
    """Turn an Azure OpenAI client error into an LLMError subclass with a short message."""

    # Keep safe classified errors unchanged, but do not trust their text blindly.
    # A callback or adapter can raise our error type with an echoed identifier.

    if isinstance(error, LLMError):
        original = str(error)
        try:
            cleaned = mask_text(original)
        except MaskingError:
            cleaned = "LLM request failed"
        return error if cleaned == original else type(error)(cleaned)

    # Timeouts; APITimeoutError is a kind of APIConnectionError, so it is checked first

    if isinstance(error, (openai.APITimeoutError, TimeoutError)):
        llm_error = LLMTimeoutError("Azure OpenAI did not respond in time")
        return llm_error

    # Network errors: Azure cannot be reached

    if isinstance(error, (openai.APIConnectionError, ConnectionError)):
        llm_error = LLMUnavailableError("Azure OpenAI is not reachable")
        return llm_error

    # Anything else without an HTTP status

    if not isinstance(error, openai.APIStatusError):
        llm_error = LLMError(f"LLM request failed: {error_summary(error)}")
        return llm_error

    # HTTP errors: only the status and Azure's error code are kept, never the error body

    status_code = error.status_code

    # Codes are provider-controlled text too; retain only fixed, recognized labels.

    allowed_codes = {CONTENT_FILTER, "DeploymentNotFound", "invalid_request"}
    error_code = (
        error.code
        if isinstance(error.code, str) and error.code in allowed_codes
        else "provider_error"
    )

    if status_code in AUTH_STATUS_CODES:
        llm_error = LLMAuthError("Azure OpenAI rejected the API key")

    elif status_code in TIMEOUT_STATUS_CODES:
        llm_error = LLMTimeoutError("Azure OpenAI did not respond in time")

    elif status_code == RATE_LIMIT_STATUS_CODE:
        llm_error = LLMUnavailableError("Azure OpenAI rate limit reached")

    elif status_code >= 500:
        llm_error = LLMUnavailableError(f"Azure OpenAI server error ({status_code} {error_code})")

    elif error_code == CONTENT_FILTER:
        llm_error = LLMRequestError("Azure OpenAI content filter blocked the request")

    elif status_code == NOT_FOUND_STATUS_CODE:
        llm_error = LLMRequestError(
            f"Azure OpenAI deployment not found, check LLM_MODEL ({error_code})"
        )

    else:
        llm_error = LLMRequestError(
            f"Azure OpenAI rejected the request ({status_code} {error_code})"
        )

    return llm_error


async def astream_llm(provider, messages, on_text, config=None):
    """Cancellation propagates into the model HTTP await; cleanup closes the iterator."""
    import anyio

    iterator = None
    text = ""
    completed = False
    try:
        iterator = provider.chat_model.astream(
            prepare_messages(messages), config=prepare_config(config)
        )
        async for chunk in iterator:
            check_reply_metadata(chunk)
            completed = completed or (
                (getattr(chunk, "response_metadata", {}) or {}).get("finish_reason") == "stop"
            )
            value = str(chunk.text)
            if not value:
                continue
            text += value
            if len(text.encode("utf-8")) > 32768:
                raise LLMError("The model answer exceeded the response limit")
        check_completion(provider, completed)
        if not text.strip():
            raise LLMError("The model returned an empty answer")
        on_text(checked_output(text.strip()))
    except Exception as error:  # noqa: BLE001

        # Translate third-party failures without exposing their private bodies.
        # asyncio.CancelledError is a BaseException and must never become an answer/error frame.

        raise to_llm_error(error) from None
    finally:
        close = getattr(iterator, "aclose", None)
        if close:
            with anyio.move_on_after(2, shield=True):
                await close()
    if not text.strip():
        raise LLMError("The model returned an empty answer")
    return text.strip()
