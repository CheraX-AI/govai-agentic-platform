"""HTTP-backed MCP entry point for stdio or streamable HTTP; no local mock startup exists."""

import os
import ssl
import sys

import httpx2 as httpx

from govai_mcp.adapters.core.http import HttpCoreAdapter
from govai_mcp.adapters.department.http import HttpDepartmentAdapter, load_document_pins
from govai_mcp.config import ConfigError, load_settings
from govai_mcp.server import create_server
from govai_mcp.transport import run_http


def main():
    """Read settings, build the server and run the chosen transport; diagnostics go to stderr."""

    # Read the settings
    try:
        settings = load_settings(os.environ)

    except ConfigError as error:
        print("STOP: " + str(error), file=sys.stderr)
        return 2

    try:
        # Load the reviewed pins and build the TLS context
        pins = load_document_pins(settings.pins_file)
        ca_file = str(settings.ca_file) if settings.ca_file else None
        tls = ssl.create_default_context(cafile=ca_file)

        # Build the department adapter
        adapter = HttpDepartmentAdapter(
            settings.base_url,
            transport=httpx.AsyncHTTPTransport(verify=tls, retries=0),
            timeout_seconds=settings.department_timeout_seconds,
            document_pins=pins,
            require_reviewed_pins=True,
            internal_hosts=settings.internal_hosts,
            max_document_bytes=settings.max_document_bytes,
            cache_seconds=settings.cache_seconds,
            synthetic=settings.synthetic,
        )

        # Build the core-service adapter for the citizen tools, when configured
        core = None
        if settings.core_base_url:
            core_ca = str(settings.core_ca_file) if settings.core_ca_file else None
            core_tls = ssl.create_default_context(cafile=core_ca)
            core = HttpCoreAdapter(
                settings.core_base_url,
                transport=httpx.AsyncHTTPTransport(verify=core_tls, retries=0),
                token=settings.core_token.get_secret_value(),
                timeout_seconds=settings.core_timeout_seconds,
            )

        # Build the MCP server
        server = create_server(
            adapter=adapter,
            tool_timeout_seconds=settings.tool_timeout_seconds,
            core=core,
        )

    except (OSError, ValueError):
        print(
            "STOP: department HTTP configuration is invalid; no mock fallback.",
            file=sys.stderr,
        )
        return 2

    # Run the chosen transport
    if settings.transport == "http":
        run_http(server, settings)
    else:
        server.run(transport="stdio")

    return 0


if __name__ == "__main__":
    sys.exit(main())
