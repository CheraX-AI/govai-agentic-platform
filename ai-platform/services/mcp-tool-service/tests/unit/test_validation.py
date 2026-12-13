"""Validation with real HTTP adapters and invalid caller/configuration inputs.

No fabricated backend responses, mock transports, fake accounts or saved samples.
"""

import asyncio
import socket
from pathlib import Path

import httpx2 as httpx
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from govai_mcp.adapters.department.base import DepartmentError
from govai_mcp.adapters.department.http import (
    HttpDepartmentAdapter,
    load_document_pins,
    validate_base_url,
)
from govai_mcp.server import create_server

FORM_ID = "demo_tin_registration"
pytestmark = pytest.mark.usefixtures("department_ready")


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("list_department_services", {"citizen_id": "other"}),
        ("list_department_services", {"url": "http://example.invalid"}),
        ("get_application_form", {}),
        ("get_application_form", {"form_id": "invalid/form"}),
        ("get_application_form", {"form_id": 123}),
        ("get_application_form", {"form_id": None}),
        ("get_application_form", {"form_id": "../private"}),
        ("get_application_form", {"form_id": FORM_ID, "subject": "other"}),
        ("get_required_documents", {"form_id": FORM_ID, "issuer": "other"}),
        ("get_form_document", {}),
        ("get_form_document", {"form_id": "invalid/form"}),
        ("get_form_document", {"form_id": FORM_ID, "url": "http://example.invalid"}),
        ("get_form_document", {"form_id": FORM_ID, "path": "../private"}),
        ("get_form_document", {"form_id": FORM_ID, "citizen_id": "other"}),
    ],
)
def test_invalid_tool_arguments_are_rejected(actual_adapter, name, arguments):
    async def scenario():
        async with Client(create_server(adapter=actual_adapter())) as client:
            reply = await client.call_tool(name, arguments)
            assert reply.is_error
            assert reply.structured_content["error"]["code"] == "invalid_arguments"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "name", ["get_citizen_profile", "save_application_draft", "unknown_tool"]
)
def test_unimplemented_and_unknown_tools_are_not_exposed(actual_adapter, name):
    async def scenario():
        async with Client(create_server(adapter=actual_adapter())) as client:
            with pytest.raises(MCPError):
                await client.call_tool(name, {})

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "url",
    [
        "ftp://department.test",
        "https://user:password@department.test",
        "https://department.test/path",
        "https://department.test?token=x",
        "https://department.test/#fragment",
        "http://department.test",
        "http://172.19.0.1",
        "https://department.test/ bad",
        "",
        "file:///private",
    ],
)
def test_unsafe_operator_origins_are_rejected(url):
    with pytest.raises(ValueError):
        validate_base_url(url)


@pytest.mark.parametrize("timeout", [0, -1, 6, float("inf"), float("nan")])
def test_invalid_request_deadlines_are_rejected(actual_adapter, timeout):
    with pytest.raises(ValueError):
        actual_adapter(timeout_seconds=timeout)


@pytest.mark.parametrize("mode", ["", "production", "http", "mock"])
def test_only_http_mode_is_supported(actual_adapter, mode):
    async def scenario():
        async with actual_adapter() as backend:
            with pytest.raises(ValueError):
                create_server(mode=mode, adapter=backend)

    asyncio.run(scenario())


@pytest.mark.parametrize("pin_error", ["sha256", "filename", "missing"])
def test_actual_go_pdf_is_rejected_with_wrong_operator_pins(actual_adapter, pin_error):
    path = (
        Path(__file__).resolve().parents[2] / "reference/department-document-pins.json"
    )
    pins = load_document_pins(path)
    key = (FORM_ID, "1.0")
    if pin_error == "missing":
        pins = {}
    else:
        value = "0" * 64 if pin_error == "sha256" else "wrong_expected_name.pdf"
        pins[key] = pins[key].model_copy(update={pin_error: value})

    async def scenario():
        async with actual_adapter(pins=pins) as backend:
            with pytest.raises(DepartmentError) as error:
                await backend.get_form_document(FORM_ID)
            expected = (
                "form_document_unavailable"
                if pin_error == "missing"
                else "form_document_version_mismatch"
            )
            assert error.value.code == expected

    asyncio.run(scenario())


def test_actual_request_obeys_its_deadline(actual_adapter):
    async def scenario():
        async with actual_adapter(timeout_seconds=1e-9) as backend:
            with pytest.raises(DepartmentError) as error:
                await backend.list_services()
            assert error.value.code == "department_timeout"

    asyncio.run(scenario())


def test_unreachable_real_socket_returns_a_safe_failure():
    # Reserve a real local socket without listening. No HTTP server is fabricated,
    # and no existing process is stopped to exercise the connection failure path.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]

        async def scenario():
            async with HttpDepartmentAdapter(
                f"http://127.0.0.1:{port}",
                transport=httpx.AsyncHTTPTransport(retries=0),
                timeout_seconds=1,
            ) as backend:
                with pytest.raises(DepartmentError) as error:
                    await backend.list_services()
                # Operating systems can refuse immediately or exhaust our deadline.
                # Both outcomes must fail closed with a fixed, non-leaking code.
                assert error.value.code in {
                    "department_unavailable",
                    "department_timeout",
                }
                assert str(error.value) == error.value.code

        asyncio.run(scenario())


def test_arbitrary_file_resource_is_rejected(actual_adapter):
    async def scenario():
        async with Client(create_server(adapter=actual_adapter())) as client:
            with pytest.raises(MCPError):
                await client.read_resource("file:///etc/passwd")

    asyncio.run(scenario())
