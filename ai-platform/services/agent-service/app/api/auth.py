"""Checks the service token that core-service sends, and reads the citizen it vouches for."""

import hmac
import ipaddress
import logging

from fastapi import HTTPException, Request

from app.api.config import AUTH_MODE_NONE
from app.api.responses import read_request_id
from app.tools.citizen_ticket import CitizenTicket

logger = logging.getLogger(__name__)

UNAUTHORIZED_DETAIL = "Missing or invalid service token."
UNAUTHORIZED_CITIZEN_DETAIL = "Missing or invalid citizen."

# core-service sends the Keycloak subject of the token it verified
CITIZEN_HEADER = "X-GovAI-Citizen"
MAX_SUBJECT_LENGTH = 255

# core-service sends the citizen ticket only for requests that may need the Application Agent
CITIZEN_TICKET_HEADER = "X-GovAI-Citizen-Ticket"
MAX_TICKET_LENGTH = 4096


# Public functions

def require_service_token(request: Request):
    """FastAPI dependency: reject the request unless it has the service token."""

    settings = request.app.state.settings

    # Local development without a token: only a caller on this machine, never one from the Docker network
    if settings.auth_mode == AUTH_MODE_NONE:
        if not is_loopback(request.client.host if request.client else ""):
            raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
        return

    # Expect exactly "Bearer <token>"
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    expected = settings.token.get_secret_value()

    # compare_digest takes the same time whichever character differs
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL, headers={"WWW-Authenticate": "Bearer"})


def require_citizen(request: Request):
    """FastAPI dependency: the service token, then the citizen subject. Returns the subject.

    The subject is trusted only because the service token proves core-service sent
    it (option B in the memory plan); it is never read from the body.
    """

    require_service_token(request)

    subject = request.headers.get(CITIZEN_HEADER, "")
    if not valid_subject(subject):
        raise HTTPException(status_code=401, detail=UNAUTHORIZED_CITIZEN_DETAIL)

    return subject


def read_citizen_ticket(request):
    """The citizen ticket as a CitizenTicket, or None when the header is missing or invalid.

    It is not a dependency: only the Application Agent uses the ticket, so it is optional.
    The value is never logged or decoded; core-service is the only verifier.
    """

    value = request.headers.get(CITIZEN_TICKET_HEADER, "")
    if not value:
        return None

    # 1-4096 printable ASCII characters without spaces
    if not valid_ticket(value):
        logger.warning("citizen ticket invalid", extra={"request_id": read_request_id(request)})
        return None

    ticket = CitizenTicket(value)

    return ticket


# Helper functions

def valid_ticket(value):

    if not 1 <= len(value) <= MAX_TICKET_LENGTH:
        return False

    for character in value:
        if not 33 <= ord(character) <= 126:
            return False

    return True


def valid_subject(subject):

    # 1-255 printable ASCII characters without spaces, like a Keycloak subject
    if not 1 <= len(subject) <= MAX_SUBJECT_LENGTH:
        return False

    for character in subject:
        if not 33 <= ord(character) <= 126:
            return False

    return True


def is_loopback(host):

    # 127.0.0.0/8 or ::1; a name or anything unparsable is not trusted
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

    return loopback
