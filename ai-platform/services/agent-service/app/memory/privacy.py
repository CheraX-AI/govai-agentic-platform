"""Only masked, encrypted state and bounded framework metadata enter checkpoints."""

import uuid

from govai_privacy import MaskingError, mask_data, mask_text
from langchain_core.messages import BaseMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.memory.encryption import EncryptedValue
from app.memory.errors import MemoryDataError

PRIVACY_VERSION = 1

# Conversation turns remain the encrypted source of truth. Checkpoints are a
# derived cache: mask every copied value without mutating the in-flight response.


def masked_state(value, depth=0):
    if depth > 16:
        raise MemoryDataError("Unsupported checkpoint state")
    try:
        if isinstance(value, BaseMessage):
            fields = mask_data(value.model_dump(mode="json"))
            return type(value).model_validate(fields)
        if isinstance(value, (list, tuple)):
            return [masked_state(item, depth + 1) for item in value]
        if isinstance(value, dict):
            cleaned = {}
            for key, item in value.items():
                safe_key = mask_text(key)
                if safe_key in cleaned:
                    raise MemoryDataError("Ambiguous checkpoint state")
                try:
                    cleaned[safe_key] = mask_data({key: item})[safe_key]
                except MaskingError:
                    cleaned[safe_key] = masked_state(item, depth + 1)
            return cleaned
        if isinstance(value, Exception):
            return "checkpoint operation failed"
        return mask_data(value)
    except (TypeError, ValueError, MaskingError):
        raise MemoryDataError("Unsupported checkpoint state") from None


# Only metadata used for graph progress and turn/attempt fencing is retained.
# Never persist arbitrary request metadata, prompts, headers or configurable keys.


def checkpoint_metadata(value):
    cleaned = {"privacy_version": PRIVACY_VERSION}
    source = value.get("source")
    if source in ("input", "loop", "update", "fork"):
        cleaned["source"] = source
    for key in ("step", "attempt"):
        item = value.get(key)
        low, high = (-1, 10000) if key == "step" else (1, 1000)
        if isinstance(item, int) and not isinstance(item, bool) and low <= item <= high:
            cleaned[key] = item
    for key in ("turn_id", "after_turn_id"):
        if key not in value:
            continue
        item = value.get(key)
        if item is None:
            cleaned[key] = None
        elif isinstance(item, str):
            try:
                cleaned[key] = str(uuid.UUID(item))
            except ValueError:
                raise MemoryDataError("Invalid checkpoint ownership metadata") from None
    parents = value.get("parents")
    if isinstance(parents, dict):
        cleaned["parents"] = mask_data(parents)
    return cleaned


def checkpoint_config(config):
    fields = config.get("configurable", {})
    return {
        "configurable": {
            key: fields[key]
            for key in ("thread_id", "checkpoint_ns", "checkpoint_id")
            if key in fields
        },
        "metadata": checkpoint_metadata(config.get("metadata", {})),
    }


def private_metadata(metadata):
    version = metadata.get("privacy_version")
    return version == PRIVACY_VERSION and not isinstance(version, bool)


# LangGraph inlines strings/numbers without calling its serializer. Box primitives
# so PostgreSQL receives only encrypted blobs, including future scalar channels.


class PrivatePostgresSaver(AsyncPostgresSaver):
    async def aget_tuple(self, config):
        saved = await super().aget_tuple(config)
        if saved is not None and not private_metadata(saved.metadata):
            # Older JSON checkpoints may inline raw scalar values. The conversation
            # service discards derived memory and restores encrypted source turns.
            raise MemoryDataError("Legacy checkpoint requires a private rebuild")
        return saved

    async def alist(self, config, *, filter=None, before=None, limit=None):
        async for saved in super().alist(
            config, filter=filter, before=before, limit=limit
        ):
            if private_metadata(saved.metadata):
                yield saved

    async def aput(self, config, checkpoint, metadata, new_versions):
        safe = checkpoint.copy()
        safe["channel_values"] = {}
        for key, value in checkpoint["channel_values"].items():
            cleaned = masked_state(value)
            if cleaned is None or isinstance(cleaned, (str, int, float, bool)):
                cleaned = EncryptedValue(cleaned)
            safe["channel_values"][key] = cleaned
        return await super().aput(
            checkpoint_config(config), safe, checkpoint_metadata(metadata), new_versions
        )

    async def aput_writes(self, config, writes, task_id, task_path=""):
        safe = [(channel, masked_state(value)) for channel, value in writes]
        return await super().aput_writes(
            checkpoint_config(config), safe, task_id, task_path
        )
