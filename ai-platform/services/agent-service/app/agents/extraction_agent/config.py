"""Extraction settings, read from .env; extraction is off unless EXTRACTION_ENABLED is true."""

import os
import re

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict

from app.agents.extraction_agent.schemas import DOCUMENT_TYPES
from app.memory.config import ENV_FILE

OCR_ENGINES = ("tesseract", "paddle", "vision")
FALLBACK_ENGINES = ("tesseract", "paddle", "none")
OCR_LAYOUTS = ("block", "document", "sparse")
DEFAULT_DOCUMENT_TYPES = "nic"
DEFAULT_OCR_ENGINE = "tesseract"
DEFAULT_OCR_LAYOUT = "block"
DEFAULT_FALLBACK_ENGINE = "tesseract"
DEFAULT_VISION_MAX_TOKENS = 2000
MIN_VISION_MAX_TOKENS, MAX_VISION_MAX_TOKENS = 256, 4096
# An Azure deployment name; never a URL or a key
DEPLOYMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DEFAULT_DEADLINE_SECONDS = 45
MIN_DEADLINE_SECONDS, MAX_DEADLINE_SECONDS = 10, 90
DEFAULT_MAX_CONCURRENT = 2
MIN_MAX_CONCURRENT, MAX_MAX_CONCURRENT = 1, 4
TRUE_VALUES = ("true", "1", "yes")
FALSE_VALUES = ("false", "0", "no", "")


# Errors

class ExtractionConfigError(ValueError):
    """The extraction settings are invalid; the message names the variable, never a secret."""


# Models

class ExtractionSettings(BaseModel):
    """Which documents are read, which OCR engine reads them, and the time and load limits."""

    model_config = ConfigDict(frozen=True)

    document_types: tuple[str, ...]
    ocr_engine: str
    ocr_layout: str
    deadline_seconds: float
    max_concurrent: int
    # Sends leftover OCR lines to the chat model; off keeps document text on this server
    model_alignment: bool
    # Only for ocr_engine "vision": the deployment, its reply limit, and the local engine used when it fails
    vision_model: str | None = None
    vision_max_tokens: int = DEFAULT_VISION_MAX_TOKENS
    ocr_fallback: str = "none"


# Public functions

def load_extraction_settings(environ=None, env_file=ENV_FILE):
    """ExtractionSettings, or None when extraction is off. environ replaces .env in tests."""

    # Read the .env file; real environment variables take priority over it
    if environ is None:
        environ = {**dotenv_values(env_file), **os.environ}

    # Extraction is off unless it is switched on explicitly
    if not read_flag(environ, "EXTRACTION_ENABLED"):
        return None

    # Check every value and build the settings
    settings = ExtractionSettings(
        document_types=read_document_types(read(environ, "EXTRACTION_DOCUMENT_TYPES")),
        ocr_engine=read_choice(environ, "EXTRACTION_OCR_ENGINE", OCR_ENGINES, DEFAULT_OCR_ENGINE),
        ocr_layout=read_choice(environ, "EXTRACTION_OCR_LAYOUT", OCR_LAYOUTS, DEFAULT_OCR_LAYOUT),
        deadline_seconds=read_number(
            environ, "EXTRACTION_DEADLINE_SECONDS", DEFAULT_DEADLINE_SECONDS, MIN_DEADLINE_SECONDS, MAX_DEADLINE_SECONDS
        ),
        max_concurrent=int(
            read_number(
                environ, "EXTRACTION_MAX_CONCURRENT", DEFAULT_MAX_CONCURRENT, MIN_MAX_CONCURRENT, MAX_MAX_CONCURRENT,
                whole=True,
            )
        ),
        model_alignment=read_flag(environ, "EXTRACTION_MODEL_ALIGNMENT"),
        **read_vision(environ),
    )

    return settings


# Helper functions

def read(environ, name):

    value = (environ.get(name) or "").strip()

    return value


def read_flag(environ, name):

    # Only true or false words, blank is false; anything else is a mistake to fix, not a silent off
    text = read(environ, name).lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False

    raise ExtractionConfigError(f"{name} must be true or false")


def read_vision(environ):

    # The vision settings are read only when the vision engine is chosen
    if read_choice(environ, "EXTRACTION_OCR_ENGINE", OCR_ENGINES, DEFAULT_OCR_ENGINE) != "vision":
        return {}

    # The vision deployment; blank means the chat deployment, which must then read images
    model = read(environ, "EXTRACTION_VISION_MODEL") or read(environ, "LLM_MODEL")
    if not DEPLOYMENT_PATTERN.match(model):
        raise ExtractionConfigError("EXTRACTION_VISION_MODEL or LLM_MODEL must name the vision deployment")

    vision = {
        "vision_model": model,
        "vision_max_tokens": int(
            read_number(
                environ, "EXTRACTION_VISION_MAX_TOKENS", DEFAULT_VISION_MAX_TOKENS, MIN_VISION_MAX_TOKENS,
                MAX_VISION_MAX_TOKENS, whole=True,
            )
        ),
        "ocr_fallback": read_choice(environ, "EXTRACTION_OCR_FALLBACK", FALLBACK_ENGINES, DEFAULT_FALLBACK_ENGINE),
    }

    return vision


def read_document_types(value):

    # Comma-separated known types, each once; blank means NIC only
    types = []
    for item in (value or DEFAULT_DOCUMENT_TYPES).split(","):
        name = item.strip().lower()
        if not name:
            continue
        if name not in DOCUMENT_TYPES:
            raise ExtractionConfigError("EXTRACTION_DOCUMENT_TYPES may hold only nic and birth_certificate")
        if name in types:
            raise ExtractionConfigError("EXTRACTION_DOCUMENT_TYPES has a duplicate")
        types.append(name)

    if not types:
        raise ExtractionConfigError("EXTRACTION_DOCUMENT_TYPES needs at least one type")

    return tuple(types)


def read_choice(environ, name, choices, default):

    # One of the fixed choices; blank means the default
    value = read(environ, name).lower() or default
    if value not in choices:
        raise ExtractionConfigError(f"{name} must be one of: {', '.join(choices)}")

    return value


def read_number(environ, name, default, low, high, whole=False):

    # A finite number within the bounds; blank means the default
    text = read(environ, name)
    if not text:
        return default

    try:
        number = int(text) if whole else float(text)

    except ValueError:
        raise ExtractionConfigError(f"{name} must be a number from {low} to {high}") from None

    if not low <= number <= high:
        raise ExtractionConfigError(f"{name} must be a number from {low} to {high}")

    return number
