"""Check the streamable HTTP transport, bearer check and ticket header against the real Go service."""

import asyncio
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx2 as httpx
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import Context
from pydantic import SecretStr

from govai_mcp.auth import read_citizen_ticket
from govai_mcp.config import ServiceSettings
from govai_mcp.server import create_server
from govai_mcp.transport import build_http_app
from tests.integration.test_packaged_entrypoint import child_environment

pytestmark = pytest.mark.usefixtures("department_ready")

FORM_ID = "demo_tin_registration"
PINS_FILE = (
    Path(__file__).resolve().parents[2] / "reference/department-document-pins.json"
)
TOOL_NAMES = {
    "list_department_services",
    "get_application_form",
    "get_required_documents",
    "get_form_document",
}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return port


def http_client(token):
    return httpx.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=10)


def mcp_client(port, token):
    url = f"http://127.0.0.1:{port}/mcp"
    transport = streamable_http_client(url, http_client=http_client(token))
    return Client(transport)


def wait_for_health(port, process=None):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if process is not None and process.poll() is not None:
            break
        try:
            reply = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1)
            if reply.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError("MCP HTTP service did not become healthy")


@pytest.fixture
def mcp_http(department_ready):
    port = free_port()
    token = secrets.token_urlsafe(48)
    env = child_environment()
    env.update(
        {
            "GOVAI_MCP_MODE": "department-http",
            "GOVAI_MCP_TRANSPORT": "http",
            "GOVAI_MCP_HTTP_HOST": "127.0.0.1",
            "GOVAI_MCP_HTTP_PORT": str(port),
            "GOVAI_DEPARTMENT_BASE_URL": department_ready,
            "GOVAI_DEPARTMENT_PINS_FILE": str(PINS_FILE),
            "MCP_TOOL_TOKEN": token,
        }
    )
    process = subprocess.Popen(
        [sys.executable, "-B", "-m", "govai_mcp"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_health(port, process)
        yield port, token
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_client_lists_tools_and_reads_a_form(mcp_http):
    port, token = mcp_http

    async def scenario():
        async with mcp_client(port, token) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools.tools} == TOOL_NAMES
            services = await client.call_tool("list_department_services", {})
            assert not services.is_error
            form = await client.call_tool("get_application_form", {"form_id": FORM_ID})
            assert form.structured_content["version"] == "1.0"

    asyncio.run(scenario())


def test_missing_or_wrong_token_gets_401_and_health_is_open(mcp_http):
    port, _ = mcp_http
    url = f"http://127.0.0.1:{port}"
    wrong = "wrong-" + secrets.token_urlsafe(24)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Accept": "application/json, text/event-stream"}
    missing = httpx.post(url + "/mcp", json=body, headers=headers, timeout=10)
    assert missing.status_code == 401
    bad_headers = {**headers, "Authorization": "Bearer " + wrong}
    bad = httpx.post(url + "/mcp", json=body, headers=bad_headers, timeout=10)
    assert bad.status_code == 401
    assert wrong not in bad.text
    assert httpx.get(url + "/healthz", timeout=10).status_code == 200


def test_two_clients_work_at_once_without_sessions(mcp_http):
    port, token = mcp_http

    async def one_call():
        async with mcp_client(port, token) as client:
            reply = await client.call_tool(
                "get_required_documents", {"form_id": FORM_ID}
            )
            return reply.is_error

    async def scenario():
        results = await asyncio.gather(one_call(), one_call())
        assert results == [False, False]

    asyncio.run(scenario())


def test_http_startup_without_token_exits_with_code_2(department_ready):
    env = child_environment()
    env.pop("MCP_TOOL_TOKEN", None)
    env.update(
        {
            "GOVAI_MCP_MODE": "department-http",
            "GOVAI_MCP_TRANSPORT": "http",
            "GOVAI_DEPARTMENT_BASE_URL": department_ready,
            "GOVAI_DEPARTMENT_PINS_FILE": str(PINS_FILE),
        }
    )
    result = subprocess.run(
        [sys.executable, "-B", "-m", "govai_mcp"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert "MCP_TOOL_TOKEN" in result.stderr


def test_citizen_ticket_header_is_read_but_never_logged(actual_adapter, capfd):
    server = create_server(adapter=actual_adapter())

    @server.tool()
    async def ticket_length(ctx: Context) -> int:
        return len(read_citizen_ticket(ctx.headers) or "")

    port = free_port()
    token = secrets.token_urlsafe(48)
    settings = ServiceSettings(
        mode="department-http",
        transport="http",
        base_url="http://127.0.0.1:5004",
        pins_file=PINS_FILE,
        ca_file=None,
        department_timeout_seconds=2,
        tool_timeout_seconds=5,
        max_document_bytes=65536,
        cache_seconds=0,
        synthetic=True,
        internal_hosts=(),
        http_host="127.0.0.1",
        http_port=port,
        allowed_hosts=(),
        tool_token=SecretStr(token),
    )
    app = build_http_app(server, settings)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False
    )
    uvicorn_server = uvicorn.Server(config)
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()
    ticket = secrets.token_urlsafe(36)
    assert len(ticket) == 48

    async def length_with(headers):
        client = httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token, **headers}, timeout=10
        )
        url = f"http://127.0.0.1:{port}/mcp"
        async with Client(streamable_http_client(url, http_client=client)) as mcp:
            reply = await mcp.call_tool("ticket_length", {})
            return reply.structured_content["result"]

    try:
        wait_for_health(port)
        header = "X-GovAI-Citizen-Ticket"
        assert asyncio.run(length_with({header: ticket})) == 48
        assert asyncio.run(length_with({})) == 0
        assert asyncio.run(length_with({header: "a" * 5000})) == 0
    finally:
        uvicorn_server.should_exit = True
        thread.join(timeout=10)

    captured = capfd.readouterr()
    assert ticket not in captured.out + captured.err


def test_unlisted_host_header_is_refused_but_the_listed_one_works(actual_adapter):
    port = free_port()
    token = secrets.token_urlsafe(48)
    settings = ServiceSettings(
        mode="department-http",
        transport="http",
        base_url="http://127.0.0.1:5004",
        pins_file=PINS_FILE,
        ca_file=None,
        department_timeout_seconds=2,
        tool_timeout_seconds=5,
        max_document_bytes=65536,
        cache_seconds=0,
        synthetic=True,
        internal_hosts=(),
        http_host="0.0.0.0",
        http_port=port,
        allowed_hosts=("127.0.0.1:*",),
        tool_token=SecretStr(token),
    )
    app = build_http_app(create_server(adapter=actual_adapter()), settings)
    # Served on loopback only; the app itself is built for a non-loopback bind
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False
    )
    uvicorn_server = uvicorn.Server(config)
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "host-check", "version": "1"},
        },
    }
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }
    url = f"http://127.0.0.1:{port}/mcp"

    try:
        wait_for_health(port)
        evil = httpx.post(
            url, json=body, headers={**headers, "Host": "evil.example:8040"}, timeout=10
        )
        good = httpx.post(url, json=body, headers=headers, timeout=10)
    finally:
        uvicorn_server.should_exit = True
        thread.join(timeout=10)

    assert 400 <= evil.status_code < 500
    assert good.status_code == 200
