"""Read-only department tools and the form PDF resource, using the official MCP SDK 2.3."""

import asyncio
import json
import math
from collections.abc import Awaitable
from contextlib import asynccontextmanager
from typing import Annotated, Any

from jsonschema import Draft202012Validator
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INVALID_PARAMS,
    CallToolResult,
    ResourceLink,
    TextContent,
    ToolAnnotations,
)

from govai_mcp.adapters.department.base import (
    DepartmentAdapter,
    DepartmentError,
)
from govai_mcp.errors import ERROR_MESSAGES, error_result
from govai_mcp.models.department import (
    ApplicationForm,
    DocumentRequirements,
    FormDocument,
    FormID,
    ServiceCatalog,
)
from govai_mcp.tools.citizen import register_citizen_tools

TOOL_TIMEOUT_SECONDS = 5


async def call_department(
    operation: Awaitable[Any], timeout_seconds=TOOL_TIMEOUT_SECONDS
) -> CallToolResult:
    """Map backend failures before the SDK wraps exceptions; never expose their text."""
    try:
        async with asyncio.timeout(timeout_seconds):
            reply = await operation
            body = reply.model_dump(mode="json", exclude_none=True)
            return CallToolResult(
                structuredContent=body,
                content=[TextContent(type="text", text=json.dumps(body))],
            )
    except DepartmentError as error:
        return error_result(error.code)
    except TimeoutError:
        return error_result("department_timeout")
    except Exception:
        return error_result("department_unavailable")


class StrictMCPServer(MCPServer):
    """Validate the raw top-level arguments before SDK coercion/extra-field handling."""

    async def list_tools(self):
        """Advertise strict top-level argument schemas to every MCP client."""
        tools = await super().list_tools()
        return [
            tool.model_copy(
                update={
                    "input_schema": {
                        **tool.input_schema,
                        "additionalProperties": False,
                    }
                }
            )
            for tool in tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        """Validate raw arguments before SDK coercion or adapter execution."""
        schemas = {tool.name: tool.input_schema for tool in await self.list_tools()}
        if name not in schemas:
            raise MCPError(code=INVALID_PARAMS, message="Unknown tool")
        if not Draft202012Validator(schemas[name]).is_valid(arguments):
            return error_result("invalid_arguments")
        return await super().call_tool(name, arguments, context)


def create_server(
    *,
    adapter: DepartmentAdapter,
    mode: str = "department-http",
    tool_timeout_seconds=TOOL_TIMEOUT_SECONDS,
    core=None,
) -> StrictMCPServer:
    """Register read-only HTTP tools; a configured adapter is always required."""
    if mode != "department-http":
        raise ValueError(
            "Only department-http mode is supported; mock startup was removed"
        )
    if adapter is None:
        raise ValueError("A configured HTTP department adapter is required")
    if not 0 < tool_timeout_seconds <= 30 or not math.isfinite(tool_timeout_seconds):
        raise ValueError("Tool timeout must be positive and at most 30 seconds")
    department = adapter

    @asynccontextmanager
    async def lifespan(_):
        """Close an HTTP adapter even when a client disconnects or shutdown fails."""
        try:
            yield {}
        finally:
            close = getattr(department, "aclose", None)
            try:
                if close is not None:
                    await close()
            finally:
                if core is not None:
                    await core.aclose()

    if core is None:
        instructions = "Read-only department form tools. No citizen-data or submission tools."
    else:
        instructions = (
            "Department form tools and the calling citizen's own profile, "
            "document status and review-only drafts. Nothing is submitted."
        )

    server = StrictMCPServer(
        "GovAI department tools",
        version="0.5.0",
        log_level="WARNING",
        lifespan=lifespan,
        instructions=instructions,
    )
    hints = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    )

    @server.tool(annotations=hints)
    async def list_department_services() -> Annotated[CallToolResult, ServiceCatalog]:
        """List the department services open for online application. Returns no citizen information."""
        return await call_department(department.list_services(), tool_timeout_seconds)

    @server.tool(annotations=hints)
    async def get_application_form(
        form_id: FormID,
    ) -> Annotated[CallToolResult, ApplicationForm]:
        """Read a catalogue-listed form's fields, formats and version. No citizen values."""
        return await call_department(department.get_form(form_id), tool_timeout_seconds)

    @server.tool(annotations=hints)
    async def get_required_documents(
        form_id: FormID,
    ) -> Annotated[CallToolResult, DocumentRequirements]:
        """Read required document types and field validation rules for the matching form version."""
        return await call_department(
            department.get_requirements(form_id), tool_timeout_seconds
        )

    @server.tool(annotations=hints)
    async def get_form_document(
        form_id: FormID,
    ) -> Annotated[CallToolResult, FormDocument]:
        """Get a versioned form PDF resource link and integrity metadata. No citizen data."""
        result = await call_department(
            department.get_form_document(form_id), tool_timeout_seconds
        )
        if not result.is_error:
            result.content.append(
                ResourceLink(
                    uri=result.structured_content["resource_uri"],
                    name=result.structured_content["filename"],
                    description="Blank department application form.",
                    mimeType="application/pdf",
                    size=result.structured_content["size_bytes"],
                )
            )
        return result

    async def read_pdf(form_id: str, version: str) -> bytes:
        """Apply the same deadline and safe errors to resource reads as tool calls."""
        try:
            async with asyncio.timeout(tool_timeout_seconds):
                return await department.read_form_document(form_id, version=version)
        except DepartmentError as error:
            code = (
                error.code if error.code in ERROR_MESSAGES else "department_unavailable"
            )
            raise ResourceError(ERROR_MESSAGES[code]) from None
        except TimeoutError:
            raise ResourceError(ERROR_MESSAGES["department_timeout"]) from None
        except Exception:
            raise ResourceError(ERROR_MESSAGES["form_document_unavailable"]) from None

    @server.resource(
        "govai-department://forms/{form_id}/{version}/document",
        name="Versioned department form PDF",
        mime_type="application/pdf",
    )
    async def department_form_pdf(form_id: str, version: str) -> bytes:
        return await read_pdf(form_id, version)

    # The citizen tools exist only when core-service is configured
    if core is not None:
        register_citizen_tools(server, core, tool_timeout_seconds)

    return server
