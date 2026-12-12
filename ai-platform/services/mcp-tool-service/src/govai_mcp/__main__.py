"""HTTP-backed MCP stdio entry point; no local mock startup exists."""

import os
import ssl
import sys
from pathlib import Path

import httpx2 as httpx

from govai_mcp.adapters.department.http import HttpDepartmentAdapter, load_document_pins
from govai_mcp.server import create_server


def main():
    """Select an explicit backend and keep diagnostics off the MCP stdout stream."""
    mode = os.environ.get("GOVAI_MCP_MODE", "")
    if mode != "department-http":
        print(
            "STOP: set GOVAI_MCP_MODE=department-http; mock startup has been removed.",
            file=sys.stderr,
        )
        return 2
    base_url = os.environ.get("GOVAI_DEPARTMENT_BASE_URL", "")
    pins_file = os.environ.get("GOVAI_DEPARTMENT_PINS_FILE", "")
    if not base_url or not pins_file:
        print(
            "STOP: HTTP mode requires GOVAI_DEPARTMENT_BASE_URL and GOVAI_DEPARTMENT_PINS_FILE.",
            file=sys.stderr,
        )
        return 2
    try:
        pins = load_document_pins(Path(pins_file))
        ca_file = os.environ.get("GOVAI_DEPARTMENT_CA_FILE") or None
        tls = ssl.create_default_context(cafile=ca_file)
        adapter = HttpDepartmentAdapter(
            base_url,
            transport=httpx.AsyncHTTPTransport(verify=tls, retries=0),
            document_pins=pins,
            require_reviewed_pins=True,
        )
        server = create_server(mode=mode, adapter=adapter)
    except (OSError, ValueError):
        print(
            "STOP: department HTTP configuration is invalid; no mock fallback.",
            file=sys.stderr,
        )
        return 2
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
