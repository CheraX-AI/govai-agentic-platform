"""Internal extraction API that core-service calls: document images in, candidate fields out."""

import asyncio
import base64
import binascii
import logging
import math

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.agents.extraction_agent.agent import (
    ExtractionInputError,
    create_extraction_agent,
)
from app.agents.extraction_agent.config import (
    ExtractionConfigError,
    load_extraction_settings,
)
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import (
    MAX_IMAGE_BYTES,
    DocumentImage,
    DocumentType,
    MediaType,
    Side,
)
from app.api.auth import require_service_token
from app.api.responses import json_response, read_request_id
from app.deadline import BUDGET_HEADER, Deadline, budget_seconds
from app.llm.provider import load_llm_provider
from app.llm.vision import create_vision_provider
from app.tools.local_ocr import LocalOcrEngine, check_local_ocr
from app.tools.vision_ocr import FallbackOcrEngine, VisionOcrEngine, check_vision

logger = logging.getLogger(__name__)

EXTRACTION_PATH = "/api/v1/extractions"
# Base64 of the largest image, and two of them plus the JSON around them
MAX_BASE64_LENGTH = 4 * math.ceil(MAX_IMAGE_BYTES / 3)
MAX_BODY_BYTES = 2 * MAX_BASE64_LENGTH + 64 * 1024
# Tesseract layout of the second reading that fills fields the first one missed
SECOND_LAYOUT = "sparse"

# Fixed error texts; core-service decides by status and code, never by text
DETAILS = {
    "not_found": "Not found.",
    "image_too_large": "The images are too large.",
    "invalid_request": "The extraction request is invalid.",
    "document_type_disabled": "This document type is not read yet.",
    "ocr_rejected": "The document could not be read.",
    "extraction_busy": "Document reading is busy. Try again shortly.",
    "extraction_unavailable": "Document reading is unavailable.",
    "extraction_failed": "Document reading failed.",
}

router = APIRouter()


# Models

class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Side
    media_type: MediaType
    data: str = Field(min_length=4, max_length=MAX_BASE64_LENGTH, repr=False)


class ExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_type: DocumentType
    images: list[ImageInput] = Field(min_length=1, max_length=2)


class ExtractionRuntime:
    """The extraction agent, its settings, and the slots that cap how many documents are read at once."""

    def __init__(self, agent, settings):

        self.agent = agent
        self.settings = settings
        self.slots = asyncio.Semaphore(settings.max_concurrent)


# Routes

@router.post(EXTRACTION_PATH, dependencies=[Depends(require_service_token)])
async def extract(request: Request):

    request_id = read_request_id(request)

    # The route answers 404 while extraction is off
    runtime = getattr(request.app.state, "extraction", None)
    if runtime is None:
        return error(request_id, 404, "not_found")

    # Refuse oversized bodies before reading them, and stop reading at the limit
    if declared_too_large(request.headers.get("content-length")):
        return error(request_id, 413, "image_too_large")
    body = await read_body(request)
    if body is None:
        return error(request_id, 413, "image_too_large")

    try:
        # Check the request and decode the images
        payload = ExtractionRequest.model_validate_json(body)
        images = decode_images(payload.images)

    except (ValidationError, ValueError):
        return error(request_id, 400, "invalid_request")

    # Only the document types switched on are read
    if payload.document_type not in runtime.settings.document_types:
        return error(request_id, 400, "document_type_disabled")

    # OCR is heavy, so a full service asks core-service to retry later
    if runtime.slots.locked():
        return error(request_id, 503, "extraction_busy")

    async with runtime.slots:
        deadline = Deadline(budget_seconds(request.headers.get(BUDGET_HEADER), runtime.settings.deadline_seconds))

        try:
            # Read the document off the event loop
            result = await run_in_threadpool(
                runtime.agent.extract, payload.document_type, images, deadline.remaining, request_id
            )

        except ExtractionInputError:
            return error(request_id, 400, "invalid_request")

        except OcrRejectedError:
            return error(request_id, 422, "ocr_rejected")

        except OcrUnavailableError:
            return error(request_id, 503, "extraction_unavailable")

        except Exception as failure:  # noqa: BLE001
            # Only the error type is logged; messages may hold document text
            logger.error("extraction failed", extra={"request_id": request_id, "error_type": type(failure).__name__})
            return error(request_id, 500, "extraction_failed")

    response = json_response(result.model_dump(mode="json"), request_id)

    return response


# Public functions

def build_extraction():
    """The ExtractionRuntime from .env, or None when extraction is off."""

    # Off unless EXTRACTION_ENABLED is true
    settings = load_extraction_settings()
    if settings is None:
        return None

    # The vision engine and model alignment both use the chat deployment's endpoint and key
    provider = None
    if settings.ocr_engine == "vision" or settings.model_alignment:
        provider = load_llm_provider()

    # The OCR engine reads the text; the chat model places leftover labels only when switched on
    engine, second_engine = build_ocr_engines(settings, provider)
    alignment = provider if settings.model_alignment else None
    agent = create_extraction_agent(engine, alignment, second_engine=second_engine)
    runtime = ExtractionRuntime(agent, settings)

    logger.info(
        "document extraction is on",
        extra={
            "document_types": list(settings.document_types),
            "ocr_engine": settings.ocr_engine,
            "ocr_fallback": settings.ocr_fallback,
            "model_alignment": settings.model_alignment,
        },
    )

    return runtime


# Helper functions

def build_ocr_engines(settings, provider):
    """The first OCR engine and the optional second reading; fails at startup when tools are missing."""

    # A local engine, with a second Tesseract layout for the fields the first one missed
    if settings.ocr_engine != "vision":
        check_local_ocr(settings.ocr_engine)
        engines = (LocalOcrEngine(settings.ocr_engine, settings.ocr_layout), second_ocr_engine(settings))
        return engines

    # The vision deployment reads both sides at once, so no second reading is needed
    check_vision()
    vision = VisionOcrEngine(create_vision_provider(provider, settings.vision_model, settings.vision_max_tokens))
    if settings.ocr_fallback == "none":
        return vision, None

    # A local engine takes over when the vision deployment is down; without its tools there is no fallback
    try:
        check_local_ocr(settings.ocr_fallback)

    except ExtractionConfigError:
        logger.warning("ocr fallback unavailable", extra={"ocr_fallback": settings.ocr_fallback})
        return vision, None

    fallback = LocalOcrEngine(settings.ocr_fallback, settings.ocr_layout)
    engines = (FallbackOcrEngine(vision, fallback), None)

    return engines


def second_ocr_engine(settings):

    # Sparse Tesseract finds the scattered labels and values of ID cards that block layout misses;
    # PaddleOCR reads the whole image either way
    if settings.ocr_engine != "tesseract" or settings.ocr_layout == SECOND_LAYOUT:
        return None

    engine = LocalOcrEngine(settings.ocr_engine, SECOND_LAYOUT)

    return engine


def error(request_id, status_code, code):

    # Log the code only; the body is fixed text
    logger.info("extraction refused", extra={"request_id": request_id, "status": status_code, "code": code})
    response = json_response({"detail": DETAILS[code], "code": code}, request_id, status_code=status_code)

    return response


def declared_too_large(content_length):

    # Only a well-formed length is compared; the body read is capped anyway
    text = (content_length or "").strip()
    too_large = text.isdigit() and int(text) > MAX_BODY_BYTES

    return too_large


async def read_body(request):

    # Read in chunks and give up past the limit, so a huge body is never held in memory
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            return None
        chunks.append(chunk)

    body = b"".join(chunks)

    return body


def decode_images(inputs):

    # Strict base64; DocumentImage checks the size and that the bytes match the media type
    images = []
    for item in inputs:
        try:
            data = base64.b64decode(item.data, validate=True)

        except binascii.Error:
            raise ValueError("Invalid base64") from None

        images.append(DocumentImage(side=item.side, media_type=item.media_type, data=data))

    return images
