"""Required real Go HTTP tests; no response mocks or skipped backend checks."""

import asyncio
import base64
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import httpx2 as httpx
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from govai_mcp.adapters.department.http import HttpDepartmentAdapter, load_document_pins
from govai_mcp.server import create_server
from tests.integration.test_packaged_entrypoint import child_environment

BASE_URL = os.environ.get("GOVAI_DEPARTMENT_LIVE_URL", "http://127.0.0.1:5004")
pytestmark = pytest.mark.usefixtures("department_ready")

FORM_ID = "demo_tin_registration"


def adapter():
    path = (
        Path(__file__).resolve().parents[2] / "reference/department-document-pins.json"
    )
    pins = load_document_pins(path)
    return HttpDepartmentAdapter(
        BASE_URL,
        transport=httpx.AsyncHTTPTransport(retries=0),
        document_pins=pins,
        require_reviewed_pins=True,
    )


def run(coro):
    return asyncio.run(coro)


def test_live_form_fields_preserve_date_and_email_formats():
    async def scenario():
        async with adapter() as backend:
            catalogue = await backend.list_services()
            assert any(
                item.form_id == FORM_ID and item.form_version == "1.0"
                for item in catalogue.services
            )
            form = await backend.get_form(FORM_ID)
            fields = {item.name: item for item in form.fields}
            assert set(fields) == {
                "full_name",
                "nic_number",
                "date_of_birth",
                "gender",
                "nationality",
                "preferred_language",
                "address_line_1",
                "address_line_2",
                "district",
                "province",
                "mobile_number",
                "email",
            }
            assert fields["address_line_2"].required is False
            assert fields["date_of_birth"].format == "date"
            assert fields["email"].format == "email"
            assert all(
                "expected_source" not in item.model_dump() for item in form.fields
            )

    run(scenario())


def test_live_requirements_preserve_actual_rules_and_nic_code():
    async def scenario():
        async with adapter() as backend:
            form = await backend.get_form(FORM_ID)
            requirements = await backend.get_requirements(FORM_ID)
            assert requirements.version == form.version
            assert [
                item.model_dump(exclude_none=True)
                for item in requirements.validation_rules
            ] == [item.model_dump(exclude_none=True) for item in form.fields]
            assert requirements.required_documents[0].document_type == "nic"
            assert requirements.required_documents[0].required is True

    run(scenario())


def test_live_mcp_resource_returns_actual_reviewed_pdf():
    async def scenario():
        async with Client(
            create_server(mode="department-http", adapter=adapter())
        ) as client:
            reply = await client.call_tool("get_form_document", {"form_id": FORM_ID})
            assert not reply.is_error
            metadata = reply.structured_content
            assert metadata["filename"] == "demo_tin_registration_v1.0.pdf"
            assert metadata["hash_verification"] == "reviewed_pin"
            payload = base64.b64decode(
                (await client.read_resource(metadata["resource_uri"])).contents[0].blob,
                validate=True,
            )
            assert len(payload) == metadata["size_bytes"] == 14689
            assert hashlib.sha256(payload).hexdigest() == metadata["sha256"]

    run(scenario())


def test_live_unknown_form_returns_safe_not_found():
    async def scenario():
        async with Client(
            create_server(mode="department-http", adapter=adapter())
        ) as client:
            reply = await client.call_tool(
                "get_application_form", {"form_id": "not_listed_form"}
            )
            assert (
                reply.is_error
                and reply.structured_content["error"]["code"] == "form_not_found"
            )

    run(scenario())


def test_live_tool_arguments_still_reject_identity_and_urls():
    async def scenario():
        async with Client(
            create_server(mode="department-http", adapter=adapter())
        ) as client:
            for extra in [{"citizen_id": "other"}, {"url": "http://example.test"}]:
                reply = await client.call_tool(
                    "get_application_form", {"form_id": FORM_ID, **extra}
                )
                assert (
                    reply.is_error
                    and reply.structured_content["error"]["code"] == "invalid_arguments"
                )

    run(scenario())


def test_live_resource_version_mismatch_is_rejected():
    async def scenario():
        async with Client(
            create_server(mode="department-http", adapter=adapter())
        ) as client:
            with pytest.raises(MCPError):
                await client.read_resource(
                    f"govai-department://forms/{FORM_ID}/999.0/document"
                )

    run(scenario())


def test_actual_department_unknown_id_and_write_method_errors():
    async def scenario():
        async with httpx.AsyncClient(
            base_url=BASE_URL, trust_env=False, follow_redirects=False, timeout=3
        ) as client:
            reply = await client.get("/forms/not_listed_form")
            assert reply.status_code == 404 and reply.json()["code"] == "form_not_found"
            assert (await client.post(f"/forms/{FORM_ID}")).status_code == 405

    run(scenario())


def test_live_stdio_client_runs_all_four_tools_in_a_separate_process(tmp_path):
    service = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(service / "scripts/check_live_department.py"),
            "--base-url",
            BASE_URL,
        ],
        env=child_environment(),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=50,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: real Go service integration complete" in result.stdout
