"""Mask complete text requests at the last common chat-provider boundary."""

from govai_privacy import MaskingError, mask_data
from langchain_core.messages import convert_to_messages

from app.llm.exceptions import LLMError

# Every current caller uses text messages. Images/audio cannot be regex-masked;
# reject them until their own approved privacy boundary exists.


def prepare_messages(messages):
    try:
        prepared = []
        for message in convert_to_messages(messages):
            content = message.content
            if not isinstance(content, str) and (
                not isinstance(content, list)
                or not all(
                    isinstance(block, str)
                    or (
                        isinstance(block, dict)
                        and block.get("type") == "text"
                        and isinstance(block.get("text"), str)
                        and set(block) <= {"type", "text"}
                    )
                    for block in content
                )
            ):
                raise MaskingError()
            fields = mask_data(message.model_dump())
            prepared.append(type(message).model_validate(fields))
        return prepared
    except (TypeError, ValueError, NotImplementedError):
        raise LLMError("External AI request could not be safely prepared") from None


# Runtime objects such as callbacks are not serialized as prompt metadata here.
# Sanitize the JSON-shaped labels that may accompany a provider invocation.


def prepare_config(config):
    if config is None:
        return None
    try:
        cleaned = dict(config)
        for key in ("metadata", "tags", "run_name"):
            if key in cleaned:
                cleaned[key] = mask_data(cleaned[key])
        return cleaned
    except (TypeError, ValueError):
        raise LLMError("External AI metadata could not be safely prepared") from None
