"""Reads the reviewed PDF pin file and rejects duplicate JSON keys."""

import json
from pathlib import Path
from typing import Any

from pydantic import Field

from govai_mcp.models.department import FormID, FormVersion, StrictModel

MAX_JSON_BYTES = 65536


class DocumentPin(StrictModel):
    """Bind reviewed PDF bytes and filename to a particular form version."""

    form_id: FormID
    version: FormVersion
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pdf$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReviewedPins(StrictModel):
    """Describe an operator-reviewed pin file and its source commit."""

    source_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    documents: list[DocumentPin] = Field(min_length=1, max_length=100)


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys instead of silently keeping the last value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def load_document_pins(path: Path) -> dict[tuple[str, str], DocumentPin]:
    """Read bounded operator configuration; tool arguments cannot supply this path."""
    with path.open("rb") as file:
        raw = file.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Document pin configuration is too large")
    config = ReviewedPins.model_validate(
        json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    )
    pins = {(pin.form_id, pin.version): pin for pin in config.documents}
    if len(pins) != len(config.documents):
        raise ValueError("Duplicate form/version pins")
    return pins
