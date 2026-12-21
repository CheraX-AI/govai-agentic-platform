"""The Application Agent's tools over the MCP tool service: one MCP session per call, run on a background event loop."""

import asyncio
import concurrent.futures
import contextvars
import logging
import re
import time
from datetime import timedelta

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError

from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.background_loop import run_on, start_loop, stop_loop
from app.tools.citizen_ticket import CitizenTicket
from app.tools.mcp_shapes import (
    draft_arguments,
    to_documents,
    to_draft,
    to_draft_result,
    to_form,
    to_profile,
    to_required,
    to_services,
)

logger = logging.getLogger(__name__)

TOOL_NAMES = (
    "list_department_services",
    "get_application_form",
    "get_required_documents",
    "get_citizen_profile",
    "get_citizen_documents",
    "save_application_draft",
    "get_application_draft",
    "review_application_draft",
)
TICKET_HEADER = "X-GovAI-Citizen-Ticket"
REQUEST_ID_HEADER = "X-Request-ID"
CLOSE_TIMEOUT_SECONDS = 10
CODE_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"

# The headers of the call in progress; the shared client adds them to each request it sends
CALL_HEADERS = contextvars.ContextVar("mcp_call_headers", default=None)

# Error codes that mean "try again later" rather than "the request is wrong"
UNAVAILABLE_SUFFIXES = ("_timeout", "_unavailable")
UNAVAILABLE_CODES = ("department_rate_limited",)


# Factory

class McpToolsFactory:
    """Built once per process; opens one MCP session per tool call on its own event loop."""

    def __init__(self, settings):

        self.settings = settings
        self.loop = start_loop("mcp-tools")
        self.thread = self.loop.thread

        try:
            # One client with one connection pool, made on the loop that uses it
            self.client = run_on(self.loop, self.make_client(), CLOSE_TIMEOUT_SECONDS)

        except Exception:
            # No loop thread is left running after a failed start
            stop_loop(self.loop, self.thread)
            raise

    def __call__(self, ticket):

        # Only a real, non-empty ticket object opens tools
        if not isinstance(ticket, CitizenTicket) or not ticket:
            raise ToolRejectedError("A citizen ticket is required")

        tools = McpApplicationTools(self, ticket)

        return tools

    def call(self, ticket, name, arguments, request_id, time_left):
        """Call one MCP tool and return its structured result. Raises ToolUnavailableError or ToolRejectedError."""

        # Only the seven port tools may be called, before any network use
        if name not in TOOL_NAMES:
            raise ToolRejectedError("Tool not allowed")

        # The call gets the configured time, cut to the time the turn has left
        timeout = self.settings.timeout_seconds
        if time_left is not None:
            timeout = min(timeout, time_left)
        if timeout <= 0:
            raise ToolUnavailableError("No time left to call the MCP tool service")

        started = time.monotonic()
        outcome = "ok"
        try:
            # Run the call on the background loop, with a little extra time for the loop itself
            future = asyncio.run_coroutine_threadsafe(self.call_async(ticket, name, arguments, request_id, timeout), self.loop)
            data = wait_for_result(future, timeout + 1)

        except ToolUnavailableError:
            outcome = "unavailable"
            raise

        except ToolRejectedError as error:
            outcome = getattr(error, "code", None) or "rejected"
            raise

        except Exception:
            outcome = "error"
            raise

        finally:
            # Fixed labels only; never the ticket, arguments or result
            logger.info(
                "mcp tool called",
                extra={"request_id": request_id, "tool": name, "outcome": outcome, "duration_ms": round((time.monotonic() - started) * 1000)},
            )

        return data

    async def call_async(self, ticket, name, arguments, request_id, timeout):

        # The ticket and token travel in headers only
        headers = {
            "Authorization": "Bearer " + self.settings.token.get_secret_value(),
            TICKET_HEADER: ticket.value,
        }
        if request_id:
            headers[REQUEST_ID_HEADER] = request_id

        # The shared client adds this call's headers to every request it sends
        reset = CALL_HEADERS.set(headers)

        try:
            result = await asyncio.wait_for(self.run_session(self.client, name, arguments, timeout), timeout)

        except McpError:
            raise ToolRejectedError("MCP tool service rejected the call") from None

        except BaseExceptionGroup as group:
            # anyio wraps errors in a group; a group of only MCP errors is still a rejection
            if only_mcp_errors(group):
                raise ToolRejectedError("MCP tool service rejected the call") from None
            raise ToolUnavailableError("MCP tool service is not reachable") from None

        except TimeoutError:
            raise ToolUnavailableError("MCP tool service timed out") from None

        except (ToolRejectedError, ToolUnavailableError):
            raise

        except Exception:  # noqa: BLE001
            # Includes httpx errors, OSError and anyio's ExceptionGroup; the text is dropped

            raise ToolUnavailableError("MCP tool service is not reachable") from None

        finally:
            CALL_HEADERS.reset(reset)

        data = read_result(result)

        return data

    def close(self):
        """Close the shared client and its transport on the loop, then stop the loop."""

        try:
            run_on(self.loop, self.client.aclose(), CLOSE_TIMEOUT_SECONDS)

        except Exception:  # noqa: BLE001
            # Closing is best effort; the loop is stopped either way

            logger.warning("mcp tools client not closed cleanly")

        finally:
            stop_loop(self.loop, self.thread)

    # Helper methods

    async def make_client(self):

        # The token is the same for every call; the ticket and request ID come from the call's headers
        async def add_call_headers(request):

            headers = CALL_HEADERS.get()
            if headers:
                request.headers.update(headers)

        client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(retries=0),
            timeout=self.settings.timeout_seconds,
            event_hooks={"request": [add_call_headers]},
        )

        return client

    async def run_session(self, client, name, arguments, timeout):

        # One MCP session for this call
        async with (
            streamable_http_client(self.settings.url, http_client=client) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(
                name, arguments, read_timeout_seconds=timedelta(seconds=timeout)
            )

        return result


# Tools

class McpApplicationTools:
    """ApplicationTools for one citizen's turn; every call carries that citizen's ticket."""

    def __init__(self, factory, ticket):

        self.factory = factory
        self.ticket = ticket

    def list_department_services(self, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "list_department_services", {}, request_id, time_left)
        services = to_services(data)

        return services

    def get_application_form(self, form_id, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "get_application_form", {"form_id": form_id}, request_id, time_left)
        form = to_form(data)

        return form

    def get_required_documents(self, form_id, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "get_required_documents", {"form_id": form_id}, request_id, time_left)
        required = to_required(data)

        return required

    def get_citizen_profile(self, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "get_citizen_profile", {}, request_id, time_left)
        profile = to_profile(data)

        return profile

    def get_citizen_documents(self, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "get_citizen_documents", {}, request_id, time_left)
        documents = to_documents(data)

        return documents

    def save_application_draft(self, draft, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "save_application_draft", draft_arguments(draft), request_id, time_left)
        result = to_draft_result(data)

        return result

    def get_application_draft(self, draft_id, request_id=None, time_left=None):

        data = self.factory.call(self.ticket, "get_application_draft", {"draft_id": draft_id}, request_id, time_left)
        draft = to_draft(data)

        return draft

    def review_application_draft(self, draft_id, request_id=None, time_left=None):

        # Core moves only a ready draft to reviewed; nothing is submitted
        data = self.factory.call(self.ticket, "review_application_draft", {"draft_id": draft_id}, request_id, time_left)
        result = to_draft_result(data)

        return result


# Helper functions

def wait_for_result(future, timeout):

    # A call that outlives its time is cancelled
    try:
        data = future.result(timeout=timeout)

    except concurrent.futures.TimeoutError:
        future.cancel()
        raise ToolUnavailableError("MCP tool service timed out") from None

    return data


def only_mcp_errors(group):

    # True when every error inside the group, however deep, is an MCP error
    for error in group.exceptions:
        if isinstance(error, BaseExceptionGroup):
            if not only_mcp_errors(error):
                return False
        elif not isinstance(error, McpError):
            return False

    return True


def read_result(result):

    # An error result: slow or unavailable codes can be retried later, anything else is a rejection
    if result.isError:
        code = ((result.structuredContent or {}).get("error") or {}).get("code")
        if isinstance(code, str) and (code.endswith(UNAVAILABLE_SUFFIXES) or code in UNAVAILABLE_CODES):
            raise ToolUnavailableError("MCP tool service is unavailable")

        # The code is kept for the log only when it looks like a fixed code
        error = ToolRejectedError("MCP tool service rejected the call")
        if isinstance(code, str) and re.fullmatch(CODE_PATTERN, code):
            error.code = code
        raise error

    # A success must carry a structured result
    data = result.structuredContent
    if not isinstance(data, dict):
        raise ToolRejectedError("MCP tool result has an unexpected shape")

    return data
