"""Checks the caller's bearer token and reads the citizen ticket header without trusting it."""

import hmac

from starlette.responses import JSONResponse

TICKET_HEADER = "x-govai-citizen-ticket"
MAX_TICKET_LENGTH = 4096


# Middleware


class BearerTokenMiddleware:
    """Pure ASGI check that every HTTP request carries the service bearer token."""

    def __init__(self, app, token, open_paths=()):

        # Keep the app, the expected header bytes and the open paths
        self.app = app
        self.expected = b"Bearer " + token.encode("ascii")
        self.open_paths = tuple(open_paths)

    async def __call__(self, scope, receive, send):

        # Pass non-HTTP scopes such as lifespan straight through
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Pass the open paths without a token
        if scope["path"] in self.open_paths:
            await self.app(scope, receive, send)
            return

        # Read the authorization header, never logging it
        given = b""
        for name, value in scope["headers"]:
            if name.lower() == b"authorization":
                given = value
                break

        # Compare in constant time
        if hmac.compare_digest(given, self.expected):
            await self.app(scope, receive, send)
            return

        # Refuse with a fixed message
        response = JSONResponse(
            {
                "error": {
                    "code": "unauthorized",
                    "message": "Missing or invalid service token.",
                }
            },
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)


def read_citizen_ticket(headers):
    """Return the ticket header when well formed; core-service is the only verifier."""

    # No headers means stdio or no HTTP request
    if headers is None:
        return None

    # Read the header value
    value = headers.get(TICKET_HEADER)
    if not value or len(value) > MAX_TICKET_LENGTH:
        return None

    # Accept printable ASCII only, never decoding or logging the value
    for character in value:
        if not 33 <= ord(character) <= 126:
            return None

    return value
