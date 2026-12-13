"""Serves the MCP server over stateless streamable HTTP with a bearer check and a health route."""

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from govai_mcp.auth import BearerTokenMiddleware
from govai_mcp.config import LOOPBACK_HOSTS

HEALTH_PATH = "/healthz"
MCP_PATH = "/mcp"


# Public functions


def build_http_app(server, settings):
    """Build the ASGI app: MCP at /mcp behind the bearer check, plus /healthz."""

    # Register the liveness route; it never calls the department
    @server.custom_route(HEALTH_PATH, methods=["GET"])
    async def health(request):

        # A fixed body; nothing is read from the request
        response = JSONResponse({"status": "ok"})
        return response

    # Use the SDK default on loopback, otherwise the configured allowed hosts
    transport_security = None
    if settings.http_host not in LOOPBACK_HOSTS:
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(settings.allowed_hosts),
            allowed_origins=[],
        )

    # Build the stateless JSON streamable HTTP app
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        transport_security=transport_security,
        host=settings.http_host,
    )

    # Wrap it with the bearer check, leaving the health path open
    wrapped = BearerTokenMiddleware(
        app, settings.tool_token.get_secret_value(), open_paths=(HEALTH_PATH,)
    )

    return wrapped


def run_http(server, settings):
    """Serve the app with uvicorn until it is stopped."""

    # Build the app
    app = build_http_app(server, settings)

    # Run uvicorn without access logs, which could hold headers
    config = uvicorn.Config(
        app,
        host=settings.http_host,
        port=settings.http_port,
        log_level="warning",
        access_log=False,
    )
    uvicorn.Server(config).run()
