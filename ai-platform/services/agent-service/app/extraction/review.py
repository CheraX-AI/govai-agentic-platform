"""Standalone local OCR review app; no GovAI session, database or provider config."""

import asyncio
from functools import partial
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.extraction.card import prepare_card
from app.extraction.models import ExtractionError
from app.extraction.pipeline import MAX_DOCUMENT_BYTES, extract_document

ROOT = Path(__file__).resolve().parent
MEDIA_TYPES = frozenset({"application/pdf", "image/png", "image/jpeg"})
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
extraction_lock = asyncio.Lock()


@app.middleware("http")
async def private_responses(request, call_next):
    """Prevent caching, external assets, framing and raw exception responses."""

    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001
        # This final HTTP boundary deliberately returns no exception details.
        # The local review process must not log private parser failure content.

        response = JSONResponse({"error": "processing_failed"}, status_code=500)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "img-src 'self' blob:; connect-src 'self'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'none'"
            ),
        }
    )
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "review.html", media_type="text/html")


@app.get("/review.js", include_in_schema=False)
def javascript():
    return FileResponse(ROOT / "review.js", media_type="text/javascript")


@app.get("/review.css", include_in_schema=False)
def stylesheet():
    return FileResponse(ROOT / "review.css", media_type="text/css")


@app.post("/extract", include_in_schema=False)
async def extract(request: Request):
    return await process_upload(request)


@app.post("/prepare-card", include_in_schema=False)
async def card_preview(request: Request):
    return await process_upload(request, crop=True)


async def process_upload(request, *, crop=False):
    # A custom header plus strict same-origin/Host checks prevents another site
    # from submitting a citizen's file through this unauthenticated local tool.

    if (
        request.headers.get("origin") != str(request.base_url).rstrip("/")
        or request.headers.get("x-govai-review") != "1"
    ):
        return JSONResponse({"error": "request_not_allowed"}, status_code=403)
    media_type = request.headers.get("content-type", "").split(";", 1)[0]
    language = request.headers.get("x-ocr-language", "en")
    layout = request.headers.get("x-ocr-layout", "block")
    ocr_engine = request.headers.get("x-ocr-engine", "tesseract")
    allowed_types = MEDIA_TYPES - {"application/pdf"} if crop else MEDIA_TYPES
    if media_type not in allowed_types:
        return JSONResponse({"error": "unsupported_type"}, status_code=415)
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        return JSONResponse({"error": "invalid_document"}, status_code=400)
    if length < 0 or length > MAX_DOCUMENT_BYTES:
        return JSONResponse({"error": "size_limit"}, status_code=413)
    if extraction_lock.locked():
        return JSONResponse({"error": "busy"}, status_code=409)

    async with extraction_lock:
        # Read the raw file stream with a cap, rather than parsing multipart data
        # or trusting a browser-supplied filename, path or Content-Length alone.

        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_DOCUMENT_BYTES:
                return JSONResponse({"error": "size_limit"}, status_code=413)
            data.extend(chunk)
        try:
            if crop:
                return await run_in_threadpool(prepare_card, bytes(data))
            result = await run_in_threadpool(
                partial(
                    extract_document,
                    bytes(data),
                    media_type,
                    include_fields=False,
                    language=language,
                    layout=layout,
                    ocr_engine=ocr_engine,
                )
            )
        except ExtractionError as error:
            return JSONResponse({"error": error.code}, status_code=422)

    pages = [
        {
            "number": page.page,
            "method": page.method,
            "text": "\n".join(line.text for line in page.lines),
            "lines": [
                {
                    "number": line.line,
                    "text": line.text,
                    "confidence": line.confidence,
                    "bbox": line.bbox,
                }
                for line in page.lines
            ],
            "flags": list(page.flags),
        }
        for page in result.pages
    ]
    return {
        "pages": pages,
        "full_text": "\n\n".join(page["text"] for page in pages),
        "flags": list(result.flags),
        "elapsed_seconds": round(result.elapsed_seconds, 3),
        "review_required": True,
        "saved": False,
        "language": language,
        "layout": layout,
        "engine": ocr_engine,
    }
