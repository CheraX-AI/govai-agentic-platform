"""The fixed error codes and messages tools return, and the error result built from them."""

import json

from mcp.types import CallToolResult, TextContent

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
    "form_document_unavailable": "The department form document is unavailable.",
    "form_document_too_large": "The form document exceeds the permitted size.",
    "invalid_form_document": "The form document is not a supported PDF.",
    "form_document_version_mismatch": "The document does not match its pinned form version.",
    "citizen_ticket_missing": "The citizen ticket is missing.",
    "core_unavailable": "The citizen data service is unavailable.",
    "core_timeout": "The citizen data request timed out.",
    "core_access_denied": "Citizen data access was denied.",
    "core_redirect_refused": "Citizen data redirects are not permitted.",
    "invalid_core_response": "The citizen data response does not match the expected contract.",
    "core_response_too_large": "The citizen data response exceeds the permitted size.",
    "core_rejected_request": "The citizen data service refused the request.",
    "draft_not_found": "The application draft was not found.",
    "draft_conflict": "The application draft changed at the same time; try again.",
}


# Public functions

def error_result(code: str) -> CallToolResult:
    """The safe error result for a code; an unknown code reads as the department being unavailable."""

    # An unknown code never reaches the caller
    if code not in ERROR_MESSAGES:
        code = "department_unavailable"

    body = {"error": {"code": code, "message": ERROR_MESSAGES[code]}}
    result = CallToolResult(
        isError=True,
        structuredContent=body,
        content=[TextContent(type="text", text=json.dumps(body))],
    )

    return result
