"""Four development-only department tools using the official MCP SDK 2.3."""
import asyncio
import json
import os
import sys
from collections.abc import Awaitable
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, CallToolResult, ResourceLink, TextContent, ToolAnnotations

from department import (
    ApplicationForm, DepartmentAdapter, DepartmentError, DocumentRequirements,
    DOCUMENT_URI, FormDocument, MockDepartmentAdapter, ServiceCatalog,
)

FORM_ID = Literal["demo_tin_registration"]
TOOL_TIMEOUT_SECONDS = 5
ERROR_MESSAGES = {
    "invalid_arguments": "Arguments do not match the tool's input schema.",
    "form_not_found": "The department form is unavailable.",
    "department_unavailable": "The department service is unavailable.",
    "department_timeout": "The department request timed out.",
    "invalid_department_response": "The department response does not match the expected contract.",
    "department_response_too_large": "The department response exceeds the permitted size.",
    "department_access_denied": "Department access was denied.",
    "department_rate_limited": "The department request was rate limited.",
    "department_redirect_refused": "Department redirects are not permitted.",
    "form_document_unavailable": "The synthetic form document is unavailable.",
    "form_document_too_large": "The form document exceeds the permitted size.",
    "invalid_form_document": "The form document is not a supported PDF.",
    "form_document_version_mismatch": "The document does not match its pinned form version.",
}


def error_result(code: str) -> CallToolResult:
    if code not in ERROR_MESSAGES:
        code = "department_unavailable"
    body = {"error": {"code": code, "message": ERROR_MESSAGES[code]}}
    return CallToolResult(isError=True, structuredContent=body,
                          content=[TextContent(type="text", text=json.dumps(body))])


async def call_department(operation: Awaitable[Any]) -> CallToolResult:
    """Map backend failures before the SDK wraps exceptions; never expose their text."""
    try:
        async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
            reply = await operation
            body = reply.model_dump(mode="json")
            return CallToolResult(structuredContent=body,
                                  content=[TextContent(type="text", text=json.dumps(body))])
    except DepartmentError as error:
        return error_result(error.code)
    except TimeoutError:
        return error_result("department_timeout")
    except Exception:
        return error_result("department_unavailable")


class StrictMCPServer(MCPServer):
    """Validate the raw top-level arguments before SDK coercion/extra-field handling."""
    async def list_tools(self):
        tools = await super().list_tools()
        return [tool.model_copy(update={"input_schema": {
            **tool.input_schema, "additionalProperties": False,
        }}) for tool in tools]

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        schemas = {tool.name: tool.input_schema for tool in await self.list_tools()}
        if name not in schemas:
            raise MCPError(code=INVALID_PARAMS, message="Unknown tool")
        if not Draft202012Validator(schemas[name]).is_valid(arguments):
            return error_result("invalid_arguments")
        return await super().call_tool(name, arguments, context)


def create_server(*, mode: str, adapter: DepartmentAdapter | None = None) -> StrictMCPServer:
    if mode != "mock":
        raise ValueError("Only explicit mock mode is implemented; no production fallback exists")
    department = adapter or MockDepartmentAdapter()
    server = StrictMCPServer(
        "GovAI mock department tools", version="0.3.0", log_level="WARNING",
        instructions="Development-only synthetic department data. No citizen-data or submission tools.",
    )
    hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=hints)
    async def list_department_services() -> Annotated[CallToolResult, ServiceCatalog]:
        """List the synthetic department's demo services. Returns no citizen information."""
        return await call_department(department.list_services())

    @server.tool(annotations=hints)
    async def get_application_form(form_id: FORM_ID) -> Annotated[CallToolResult, ApplicationForm]:
        """Get the current mock form fields and version from the department adapter."""
        return await call_department(department.get_form(form_id))

    @server.tool(annotations=hints)
    async def get_required_documents(form_id: FORM_ID) -> Annotated[CallToolResult, DocumentRequirements]:
        """Get the mock form's required documents and its matching version."""
        return await call_department(department.get_requirements(form_id))

    @server.tool(annotations=hints)
    async def get_form_document(form_id: FORM_ID) -> Annotated[CallToolResult, FormDocument]:
        """Get a versioned synthetic PDF resource link and integrity metadata. No citizen data."""
        result = await call_department(department.get_form_document(form_id))
        if not result.is_error:
            result.content.append(ResourceLink(
                uri=DOCUMENT_URI, name="demo_tin_registration_v1.pdf",
                description="Blank synthetic demonstration form; not an official IRD form.",
                mimeType="application/pdf", size=result.structured_content["size_bytes"],
            ))
        return result

    @server.resource(DOCUMENT_URI, name="Synthetic TIN form version 1.0",
                     description="Development-only blank PDF; not an official application.",
                     mime_type="application/pdf")
    async def demo_form_pdf() -> bytes:
        try:
            async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
                return await department.read_form_document("demo_tin_registration")
        except DepartmentError as error:
            code = error.code if error.code in ERROR_MESSAGES else "department_unavailable"
            raise ResourceError(ERROR_MESSAGES[code]) from None
        except TimeoutError:
            raise ResourceError(ERROR_MESSAGES["department_timeout"]) from None
        except Exception:
            raise ResourceError(ERROR_MESSAGES["form_document_unavailable"]) from None

    return server


if __name__ == "__main__":
    mode = os.environ.get("GOVAI_MCP_MODE", "")
    if mode != "mock":
        print("STOP: set GOVAI_MCP_MODE=mock for this development-only server.", file=sys.stderr)
        sys.exit(2)
    create_server(mode=mode).run(transport="stdio")
