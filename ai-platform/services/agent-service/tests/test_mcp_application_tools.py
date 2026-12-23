"""Tests for app/tools/mcp_application_tools.py against a fake MCP server on real loopback HTTP."""

import asyncio
import secrets
import socket
import threading
import time

import pytest
import uvicorn
from mcp.server.fastmcp import Context, FastMCP
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, ErrorData, TextContent

from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.agents.application_agent.schemas import DraftInput, FieldValue
from app.tools.citizen_ticket import CitizenTicket
from app.tools.mcp_application_tools import McpToolsFactory, only_mcp_errors
from app.tools.mcp_config import McpToolSettings

TOKEN = "tok-" + secrets.token_urlsafe(40)
TICKET_TEXT = "synthetic-" + secrets.token_urlsafe(24)
SEEN: list[dict[str, object]] = []


# Fakes

def reply(data=None, error_code=None):

    # A tool result the way the real server sends it: structured content plus a text copy
    if error_code is not None:
        data = {"error": {"code": error_code, "message": "fixed"}}
    result = CallToolResult(structuredContent=data, content=[TextContent(type="text", text="{}")], isError=error_code is not None)

    return result


def see(ctx, keys=None):

    # Record what the server saw; never the ticket itself
    headers = ctx.request_context.request.headers
    SEEN.append(
        {
            "auth_ok": headers.get("authorization") == "Bearer " + TOKEN,
            "ticket_length": len(headers.get("x-govai-citizen-ticket") or ""),
            "request_id": headers.get("x-request-id"),
            "keys": keys,
        }
    )


def labelled_fields():

    fields = [
        {"name": "full_name", "type": "string", "required": True, "label": "full name", "source": "profile"},
        {"name": "email", "type": "string", "format": "email", "required": True, "label": "email address", "source": "citizen_input"},
    ]

    return fields


def build_fake_server(port):

    fake = FastMCP("fake-tools", host="127.0.0.1", port=port, stateless_http=True, json_response=True)

    @fake.tool()
    async def list_department_services(ctx: Context):
        see(ctx)
        services = [{"service_id": "svc_tin", "form_id": "demo_tin_registration", "form_version": "1.0", "title": "TIN registration"}]
        return reply({"services": services})

    @fake.tool()
    async def get_application_form(form_id: str, ctx: Context):
        see(ctx)
        if form_id == "missing":
            return reply(error_code="form_not_found")
        if form_id == "busy":
            return reply(error_code="department_timeout")
        if form_id == "slow":
            await asyncio.sleep(3)
        fields = labelled_fields() if form_id == "labelled_form" else [{"name": "full_name", "type": "string", "required": True}]
        return reply({"form_id": form_id, "version": "1.0", "title": "Form", "fields": fields})

    @fake.tool()
    async def get_required_documents(form_id: str, ctx: Context):
        see(ctx)
        return reply({"form_id": form_id, "version": "1.0", "validation_rules": [], "required_documents": [{"document_type": "nic", "required": True, "title": "National Identity Card"}]})

    @fake.tool()
    async def get_citizen_profile(ctx: Context):
        see(ctx)
        return reply({"fields": {"full_name": {"value": "Test Citizen", "source": "profile"}}})

    @fake.tool()
    async def get_citizen_documents(ctx: Context):
        see(ctx)
        return reply({"documents": [{"document_id": "doc1", "document_type": "nic", "review_status": "confirmed"}]})

    @fake.tool()
    async def save_application_draft(form_id: str, form_version: str, field_values: dict, missing_fields: list, ctx: Context, draft_id: str | None = None):
        # The argument keys the call carried, never the values
        keys = {"form_id", "form_version", "field_values", "missing_fields"}
        if draft_id is not None:
            keys.add("draft_id")
        see(ctx, keys)
        return reply({"draft_id": "d1", "status": "incomplete", "validation_errors": []})

    @fake.tool()
    async def review_application_draft(draft_id: str, ctx: Context):
        see(ctx, {"draft_id"})
        return reply({"draft_id": draft_id, "status": "reviewed"})

    return fake


def free_port():

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    return port


def make_factory(port, timeout=5):

    settings = McpToolSettings(url=f"http://127.0.0.1:{port}/mcp", token=TOKEN, timeout_seconds=timeout, internal_hosts=())
    factory = McpToolsFactory(settings)

    return factory


# Fixtures

@pytest.fixture(scope="module")
def fake_server():

    port = free_port()
    config = uvicorn.Config(build_fake_server(port).streamable_http_app(), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait until the port accepts connections
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.1)

    yield port

    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def factory(fake_server):

    made = make_factory(fake_server)

    yield made

    made.close()


@pytest.fixture
def tools(factory):

    return factory(CitizenTicket(TICKET_TEXT))


# Tests

def test_services_call_carries_the_token_ticket_and_request_id(tools):

    services = tools.list_department_services(request_id="r1", time_left=5)

    assert services[0].service_id == "svc_tin"
    assert SEEN[-1]["auth_ok"] is True
    assert SEEN[-1]["ticket_length"] == len(TICKET_TEXT)
    assert SEEN[-1]["request_id"] == "r1"


def test_labelled_form_converts(tools):

    form = tools.get_application_form("labelled_form", time_left=5)

    assert form.fields[1].type == "email"
    assert form.fields[1].source == "citizen_input"


def test_form_without_labels_is_rejected(tools):

    with pytest.raises(ToolRejectedError):
        tools.get_application_form("demo_tin_registration", time_left=5)


def test_required_documents_keep_the_title(tools):

    required = tools.get_required_documents("demo_tin_registration", time_left=5)

    assert required[0].title == "National Identity Card"


def test_profile_documents_and_save_convert(tools):

    profile = tools.get_citizen_profile(time_left=5)
    documents = tools.get_citizen_documents(time_left=5)
    draft = DraftInput(form_id="demo_tin_registration", form_version="1.0", field_values={"full_name": FieldValue(value="Test Citizen", source="profile")})
    result = tools.save_application_draft(draft, time_left=5)

    assert profile.fields["full_name"].source == "profile"
    assert documents[0].document_type == "nic"
    assert result.status == "incomplete"
    assert SEEN[-1]["keys"] == {"form_id", "form_version", "field_values", "missing_fields"}


def test_error_results_map_to_the_port_errors(tools):

    with pytest.raises(ToolRejectedError):
        tools.get_application_form("missing", time_left=5)
    with pytest.raises(ToolUnavailableError):
        tools.get_application_form("busy", time_left=5)


def test_tool_the_server_lacks_is_rejected(tools):

    with pytest.raises(ToolRejectedError):
        tools.get_application_draft("d1", time_left=5)


def test_tool_outside_the_port_is_refused_before_any_request(factory):

    count = len(SEEN)

    with pytest.raises(ToolRejectedError):
        factory.call(CitizenTicket(TICKET_TEXT), "delete_everything", {}, None, 5)

    assert len(SEEN) == count


def test_slow_tool_stops_at_the_time_left(tools):

    started = time.monotonic()

    with pytest.raises(ToolUnavailableError):
        tools.get_application_form("slow", time_left=0.5)

    assert time.monotonic() - started < 2.5


def test_no_time_left_makes_no_request(tools):

    count = len(SEEN)

    with pytest.raises(ToolUnavailableError):
        tools.list_department_services(time_left=0)

    assert len(SEEN) == count


def test_unreachable_server_is_unavailable():

    made = make_factory(free_port())
    try:
        tools = made(CitizenTicket(TICKET_TEXT))
        with pytest.raises(ToolUnavailableError):
            tools.list_department_services(time_left=5)
    finally:
        made.close()


@pytest.mark.parametrize("ticket", ["plain-string", CitizenTicket(""), None])
def test_factory_needs_a_real_ticket_object(factory, ticket):

    with pytest.raises(ToolRejectedError):
        factory(ticket)


def test_logs_never_hold_the_ticket_or_the_token(tools, caplog):

    caplog.set_level("INFO")

    tools.list_department_services(request_id="r1", time_left=5)
    tools.get_required_documents("demo_tin_registration", time_left=5)
    tools.get_citizen_profile(time_left=5)
    with pytest.raises(ToolRejectedError):
        tools.get_application_form("missing", time_left=5)

    assert "mcp tool called" in caplog.text
    assert TICKET_TEXT not in caplog.text
    assert TOKEN not in caplog.text


def test_closing_the_factory_stops_its_loop(fake_server):

    made = make_factory(fake_server)
    assert made.loop.is_running()

    made.close()

    end = time.monotonic() + 5
    while made.loop.is_running() and time.monotonic() < end:
        time.sleep(0.05)
    assert not made.loop.is_running()


def test_group_of_only_mcp_errors_is_a_rejection():

    error = McpError(ErrorData(code=-32000, message="synthetic"))

    assert only_mcp_errors(BaseExceptionGroup("g", [error, ExceptionGroup("inner", [error])]))
    assert not only_mcp_errors(BaseExceptionGroup("g", [error, OSError("synthetic")]))


def test_failed_start_leaves_no_loop_thread(fake_server, monkeypatch):

    async def broken(self):
        raise RuntimeError("synthetic start failure")

    monkeypatch.setattr(McpToolsFactory, "make_client", broken)
    before = [thread for thread in threading.enumerate() if thread.name == "mcp-tools"]

    with pytest.raises(RuntimeError):
        make_factory(fake_server)

    after = [thread for thread in threading.enumerate() if thread.name == "mcp-tools"]
    assert len(after) == len(before)


def test_review_returns_the_reviewed_draft(tools):

    result = tools.review_application_draft("d1", time_left=5)

    assert result.draft_id == "d1" and result.status == "reviewed"
    assert SEEN[-1]["keys"] == {"draft_id"}
