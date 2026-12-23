"""Image-reading calls to an Azure OpenAI vision deployment, used only by document extraction."""

import base64
import logging
import time

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import tracing_context

from app.llm.exceptions import LLMError, LLMTimeoutError, LLMUnavailableError
from app.llm.provider import (
    MAX_RETRIES,
    RETRY_DELAY_SECONDS,
    RETRY_MIN_SECONDS,
    check_completion,
    check_reply_metadata,
    create_llm_provider,
    to_llm_error,
)
from app.llm.safety import checked_output

logger = logging.getLogger(__name__)

# Images cannot be masked like text, so this path is separate from invoke_llm and is
# used only for documents the citizen uploaded to be read; tracing is always off here
IMAGE_DETAIL = "high"


# Public functions

def create_vision_provider(provider, model, max_tokens):
    """A provider like provider, but on the vision deployment, at temperature 0 and with its own token limit."""

    settings = provider.settings.model_copy(update={"model": model, "max_tokens": max_tokens, "temperature": 0})
    vision = create_llm_provider(settings)

    return vision


def build_vision_messages(prompt, images):
    """System prompt, then for each image a "Side: front|back" text part and the image itself."""

    parts = []
    for image in images:
        encoded = base64.b64encode(image.data).decode("ascii")
        parts.append({"type": "text", "text": f"Side: {image.side}"})
        parts.append({"type": "image_url", "image_url": {"url": f"data:{image.media_type};base64,{encoded}", "detail": IMAGE_DETAIL}})

    messages = [SystemMessage(content=prompt), HumanMessage(content=parts)]

    return messages


def invoke_vision(provider, prompt, images, seconds_left):
    """The model's reply text for the images, within seconds_left(); one retry on a dropped call. Raises LLMError."""

    messages = build_vision_messages(prompt, images)

    retries = 0
    while True:
        timeout = min(provider.settings.timeout_seconds, seconds_left())

        try:
            answer = invoke_once(provider, messages, timeout)
            return answer

        except LLMUnavailableError:

            # A timeout is not retried: a second try would have even less time
            retries += 1
            if retries > MAX_RETRIES or seconds_left() < RETRY_MIN_SECONDS + RETRY_DELAY_SECONDS:
                raise

        time.sleep(RETRY_DELAY_SECONDS)


# Helper functions

def invoke_once(provider, messages, timeout):

    # No time left means no request
    if timeout <= 0:
        raise LLMTimeoutError("No time left to ask Azure OpenAI")

    try:
        # Tracing stays off, so the images and the reply never reach LangSmith
        with tracing_context(enabled=False):
            reply = provider.chat_model.invoke(messages, timeout=timeout)

    except Exception as error:  # noqa: BLE001
        # Only the error class is kept; provider bodies may echo the request
        raise to_llm_error(error) from None

    # Refuse filtered, cut or tool-calling replies, then check the text itself
    check_reply_metadata(reply)
    check_completion(provider, reply.response_metadata.get("finish_reason") == "stop")
    answer = str(reply.text).strip()
    if not answer:
        raise LLMError("The model returned an empty answer")
    checked_output(answer)

    # Log the size only, never the text
    logger.info("vision answer generated", extra={"model": provider.settings.model, "answer_length": len(answer)})

    return answer
