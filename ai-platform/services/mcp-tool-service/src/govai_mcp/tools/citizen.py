"""The citizen's own profile, document status and review-only drafts, read through core-service with the caller's ticket."""

import asyncio
import json
import re
from typing import Annotated

from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from govai_mcp.adapters.core.base import CoreError
from govai_mcp.auth import read_citizen_ticket
from govai_mcp.errors import error_result
from govai_mcp.models.citizen import (
    ApplicationDraft,
    CitizenDocuments,
    CitizenProfile,
    DraftResult,
    DraftReview,
    FieldName,
    FieldValue,
    RecordID,
)
from govai_mcp.models.department import FormID, FormVersion

REQUEST_ID_PATTERN = r"^[A-Za-z0-9-]{1,64}$"


# Public functions

def register_citizen_tools(server, core, timeout_seconds):
    """Register the five citizen tools; none takes a citizen ID, core-service derives the owner from the ticket."""

    read_hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    write_hints = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read_hints)
    async def get_citizen_profile(ctx: Context) -> Annotated[CallToolResult, CitizenProfile]:
        """Read the calling citizen's confirmed profile values. The citizen comes from the ticket, never an argument."""

        async def operation(ticket, request_id):
            reply = await core.get_profile(ticket, request_id)
            return reply

        result = await call_core(ctx, operation, timeout_seconds)

        return result

    @server.tool(annotations=read_hints)
    async def get_citizen_documents(ctx: Context) -> Annotated[CallToolResult, CitizenDocuments]:
        """Read the calling citizen's document types and review status only, no values."""

        async def operation(ticket, request_id):
            reply = await core.get_documents(ticket, request_id)
            return reply

        result = await call_core(ctx, operation, timeout_seconds)

        return result

    @server.tool(annotations=write_hints)
    async def save_application_draft(
        ctx: Context,
        form_id: FormID,
        form_version: FormVersion,
        field_values: dict[FieldName, FieldValue],
        missing_fields: list[FieldName],
        draft_id: RecordID | None = None,
    ) -> Annotated[CallToolResult, DraftResult]:
        """Save a review-only draft for the calling citizen. Nothing is submitted."""

        # Core checks every value again; this only fixes the request shape
        values = {}
        for name, item in field_values.items():
            values[name] = item.model_dump()

        body = {"form_id": form_id, "form_version": form_version, "field_values": values, "missing_fields": list(missing_fields)}
        if draft_id is not None:
            body["draft_id"] = draft_id

        async def operation(ticket, request_id):
            reply = await core.save_draft(ticket, body, request_id)
            return reply

        result = await call_core(ctx, operation, timeout_seconds)

        return result

    @server.tool(annotations=read_hints)
    async def get_application_draft(ctx: Context, draft_id: RecordID) -> Annotated[CallToolResult, ApplicationDraft]:
        """Read one of the calling citizen's saved drafts."""

        async def operation(ticket, request_id):
            reply = await core.get_draft(ticket, draft_id, request_id)
            return reply

        result = await call_core(ctx, operation, timeout_seconds)

        return result

    @server.tool(annotations=write_hints)
    async def review_application_draft(ctx: Context, draft_id: RecordID) -> Annotated[CallToolResult, DraftReview]:
        """Record that the calling citizen checked and confirmed a ready draft. Nothing is submitted."""

        async def operation(ticket, request_id):
            reply = await core.review_draft(ticket, draft_id, request_id)
            return reply

        result = await call_core(ctx, operation, timeout_seconds)

        return result


async def call_core(ctx, operation, timeout_seconds):
    """Run one core call with the caller's ticket; failures become fixed error results."""

    # The ticket is passed on unread; core-service is the only verifier
    ticket = read_ticket(ctx)
    if ticket is None:
        result = error_result("citizen_ticket_missing")
        return result

    request_id = read_request_id(ctx)
    try:
        async with asyncio.timeout(timeout_seconds):
            reply = await operation(ticket, request_id)

    except CoreError as error:
        result = error_result(error.code)
        return result
    except TimeoutError:
        result = error_result("core_timeout")
        return result
    except Exception:  # noqa: BLE001 - the text is never exposed
        result = error_result("core_unavailable")
        return result

    body = reply.model_dump(mode="json")
    result = CallToolResult(structuredContent=body, content=[TextContent(type="text", text=json.dumps(body))])

    return result


# Helper functions

def read_ticket(ctx):

    # Module level, so tests can replace it
    ticket = read_citizen_ticket(ctx.headers)

    return ticket


def read_request_id(ctx):

    # The caller's request ID is passed on only when it is safe
    headers = ctx.headers
    value = headers.get("x-request-id") if headers else None
    if value and re.fullmatch(REQUEST_ID_PATTERN, value):
        return value

    return None
