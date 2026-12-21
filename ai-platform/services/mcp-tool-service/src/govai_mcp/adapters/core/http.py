"""Calls the core-service /internal/v1 API with the service token and the citizen's ticket."""

import asyncio
import json
import math
import re

import httpx2 as httpx
from pydantic import ValidationError

from govai_mcp.adapters.core.base import CoreError
from govai_mcp.adapters.department.http import validate_base_url
from govai_mcp.adapters.department.pins import MAX_JSON_BYTES, unique_object
from govai_mcp.models.citizen import (
    RECORD_ID_PATTERN,
    ApplicationDraft,
    CitizenDocuments,
    CitizenProfile,
    DraftResult,
    DraftReview,
)

MAX_TIMEOUT_SECONDS = 5
TICKET_HEADER = "X-GovAI-Citizen-Ticket"


# Adapter

class HttpCoreAdapter:
    """Reads the citizen's profile, documents and drafts from core-service; the ticket decides whose."""

    def __init__(self, base_url, transport, token, timeout_seconds=3.0):

        # Plain HTTP is allowed for loopback only; the transport and a valid token are required
        origin = validate_base_url(base_url)
        if transport is None:
            raise ValueError("An explicit core transport is required")
        if not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS or not math.isfinite(timeout_seconds):
            raise ValueError("Core timeout must be positive and at most five seconds")
        if not isinstance(token, str) or not 32 <= len(token) <= 8192:
            raise ValueError("Core token is invalid")
        for character in token:
            if not 33 <= ord(character) <= 126:
                raise ValueError("Core token is invalid")

        self.timeout = timeout_seconds
        self.client = httpx.AsyncClient(
            base_url=origin,
            transport=transport,
            timeout=timeout_seconds,
            trust_env=False,
            follow_redirects=False,
            headers={"Accept-Encoding": "identity", "Authorization": "Bearer " + token},
        )

    async def aclose(self):
        """Release pooled connections when the MCP lifespan ends."""

        await self.client.aclose()

    async def get_profile(self, ticket, request_id=None):
        """The citizen's confirmed profile values."""

        data = await self.request("GET", "internal/v1/profile", ticket, request_id)
        profile = self.parse(CitizenProfile, data)

        return profile

    async def get_documents(self, ticket, request_id=None):
        """The citizen's document types and review status."""

        data = await self.request("GET", "internal/v1/documents", ticket, request_id)
        documents = self.parse(CitizenDocuments, data)

        return documents

    async def save_draft(self, ticket, body, request_id=None):
        """Create or update the citizen's draft for a form."""

        data = await self.request("PUT", "internal/v1/drafts", ticket, request_id, body=body, not_found="draft_not_found")
        result = self.parse(DraftResult, data)

        return result

    async def get_draft(self, ticket, draft_id, request_id=None):
        """One of the citizen's drafts."""

        # An unsafe ID never becomes a request path
        if not isinstance(draft_id, str) or re.fullmatch(RECORD_ID_PATTERN, draft_id) is None:
            raise CoreError("draft_not_found")

        data = await self.request("GET", f"internal/v1/drafts/{draft_id}", ticket, request_id, not_found="draft_not_found")
        draft = self.parse(ApplicationDraft, data)

        return draft

    async def review_draft(self, ticket, draft_id, request_id=None):
        """Record the citizen's confirmation of a ready draft; nothing is submitted."""

        # An unsafe ID never becomes a request path
        if not isinstance(draft_id, str) or re.fullmatch(RECORD_ID_PATTERN, draft_id) is None:
            raise CoreError("draft_not_found")

        path = f"internal/v1/drafts/{draft_id}/review"
        data = await self.request("POST", path, ticket, request_id, not_found="draft_not_found")
        result = self.parse(DraftReview, data)

        return result

    # Helper methods

    def parse(self, model, data):

        # A reply that breaks the contract is refused, and its text never leaves
        try:
            parsed = model.model_validate(data)

        except ValidationError:
            raise CoreError("invalid_core_response") from None

        return parsed

    async def request(self, method, path, ticket, request_id=None, body=None, not_found="core_unavailable"):

        # The ticket and the body are sent as given; none of them is ever put in an error
        headers = {"Accept": "application/json", TICKET_HEADER: ticket}
        if request_id:
            headers["X-Request-ID"] = request_id
        content = None
        if body is not None:
            content = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        try:
            async with asyncio.timeout(self.timeout):
                async with self.client.stream(method, path, headers=headers, content=content) as response:
                    data = await self.read_response(response, not_found)

        except CoreError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise CoreError("core_timeout") from None
        except httpx.RequestError:
            raise CoreError("core_unavailable") from None

        return data

    async def read_response(self, response, not_found):

        # Map the status first; error bodies are never read
        status = response.status_code
        check_status(status, not_found)

        # Only a bounded, unencoded JSON object is accepted
        media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media != "application/json":
            raise CoreError("invalid_core_response")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise CoreError("invalid_core_response")

        length = response.headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdigit():
                raise CoreError("invalid_core_response")
            if int(length) > MAX_JSON_BYTES:
                raise CoreError("core_response_too_large")

        # Content-Length is only a hint; the limit is enforced while streaming too
        body = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=4096):
            body.extend(chunk)
            if len(body) > MAX_JSON_BYTES:
                raise CoreError("core_response_too_large")

        try:
            data = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)

        except (ValueError, UnicodeError, RecursionError):
            raise CoreError("invalid_core_response") from None
        if not isinstance(data, dict):
            raise CoreError("invalid_core_response")

        return data


# Helper functions

def check_status(status, not_found):

    # One fixed code per status class
    if status == 200:
        return
    if status == 400:
        raise CoreError("core_rejected_request")
    if status in (401, 403):
        raise CoreError("core_access_denied")
    if status == 404:
        raise CoreError(not_found)
    if status == 409:
        raise CoreError("draft_conflict")
    if 300 <= status < 400:
        raise CoreError("core_redirect_refused")
    if status >= 500 or status == 429:
        raise CoreError("core_unavailable")

    raise CoreError("invalid_core_response")
