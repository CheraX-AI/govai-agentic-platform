"""Protocol-boundary tests with an MCP client; no external backend or credentials."""
import asyncio
import base64
import hashlib

from mcp import Client
from mcp.shared.exceptions import MCPError
import pytest

from department import DOCUMENT_URI, MAX_DOCUMENT_BYTES, DepartmentError, MockDepartmentAdapter
from server import create_server


EXPECTED = {"list_department_services", "get_application_form", "get_required_documents", "get_form_document"}


def run(coro):
    return asyncio.run(coro)


def test_tool_discovery_and_consistent_form_data():
    async def scenario():
        async with Client(create_server(mode="mock")) as client:
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == EXPECTED
            for tool in tools:
                assert tool.input_schema["additionalProperties"] is False
                assert tool.output_schema
                assert tool.annotations.read_only_hint is True
            calls = [
                ("list_department_services", {}),
                ("get_application_form", {"form_id": "demo_tin_registration"}),
                ("get_required_documents", {"form_id": "demo_tin_registration"}),
            ]
            result = []
            for name, args in calls:
                reply = await client.call_tool(name, args)
                assert not reply.is_error
                data = reply.structured_content
                assert data["data_source"] == "mock" and data["synthetic"] is True
                assert data["official_submission_supported"] is False
                result.append(data)
            service = result[0]["services"][0]
            assert service["form_version"] == result[1]["version"] == result[2]["version"] == "1.0"
            assert service["form_id"] == result[1]["form_id"] == result[2]["form_id"]
            assert {field["name"] for field in result[1]["fields"]} == {
                "full_name", "nic_number", "date_of_birth", "email",
            }
            assert result[2]["required_documents"] == [{"document_type": "NIC", "required": True}]
    run(scenario())


@pytest.mark.parametrize("name,args", [
    ("list_department_services", {"citizen_id": "other"}),
    ("list_department_services", {"url": "http://example.invalid"}),
    ("get_application_form", {}),
    ("get_application_form", {"form_id": "another_form"}),
    ("get_application_form", {"form_id": 123}),
    ("get_application_form", {"form_id": None}),
    ("get_application_form", {"form_id": "../private"}),
    ("get_application_form", {"form_id": "demo_tin_registration", "subject": "other"}),
    ("get_required_documents", {"form_id": "demo_tin_registration", "issuer": "other"}),
    ("get_form_document", {}),
    ("get_form_document", {"form_id": "unknown"}),
    ("get_form_document", {"form_id": "demo_tin_registration", "url": "https://example.invalid"}),
    ("get_form_document", {"form_id": "demo_tin_registration", "path": "../private"}),
    ("get_form_document", {"form_id": "demo_tin_registration", "citizen_id": "other"}),
])
def test_invalid_arguments_are_rejected_before_adapter_call(name, args):
    class MustNotRun(MockDepartmentAdapter):
        async def list_services(self): raise AssertionError("Adapter called with invalid input")
        async def get_form(self, form_id): raise AssertionError("Adapter called with invalid input")
        async def get_requirements(self, form_id): raise AssertionError("Adapter called with invalid input")
        async def get_form_document(self, form_id): raise AssertionError("Adapter called with invalid input")
    async def scenario():
        async with Client(create_server(mode="mock", adapter=MustNotRun())) as client:
            reply = await client.call_tool(name, args)
            assert reply.is_error
            assert reply.structured_content["error"]["code"] == "invalid_arguments"
    run(scenario())


def test_form_document_resource_and_metadata_match():
    async def scenario():
        async with Client(create_server(mode="mock")) as client:
            result = await client.call_tool("get_form_document", {"form_id": "demo_tin_registration"})
            assert not result.is_error
            metadata = result.structured_content
            assert metadata["synthetic"] is True and metadata["data_source"] == "mock"
            assert metadata["official_submission_supported"] is False
            assert metadata["form_id"] == "demo_tin_registration" and metadata["version"] == "1.0"
            assert metadata["resource_uri"] == DOCUMENT_URI
            links = [item for item in result.content if item.type == "resource_link"]
            assert len(links) == 1 and str(links[0].uri) == DOCUMENT_URI
            resources = (await client.list_resources()).resources
            assert {str(item.uri) for item in resources} == {DOCUMENT_URI}
            content = (await client.read_resource(DOCUMENT_URI)).contents
            assert len(content) == 1 and content[0].mime_type == "application/pdf"
            payload = base64.b64decode(content[0].blob, validate=True)
            assert payload.startswith(b"%PDF-") and b"%%EOF" in payload[-1024:]
            assert metadata["size_bytes"] == len(payload) <= MAX_DOCUMENT_BYTES
            assert metadata["sha256"] == hashlib.sha256(payload).hexdigest()
            for uri in ("file:///etc/passwd", "govai-mock://forms/other/1.0/document"):
                with pytest.raises(MCPError): await client.read_resource(uri)
    run(scenario())


@pytest.mark.parametrize("case,expected", [
    ("missing", "form_document_unavailable"),
    ("not_pdf", "invalid_form_document"),
    ("oversize", "form_document_too_large"),
    ("modified", "form_document_version_mismatch"),
])
def test_document_failures_are_closed_and_safe(tmp_path, case, expected):
    path = tmp_path / "private-test-document.pdf"
    if case == "not_pdf": path.write_bytes(b"not a PDF")
    elif case == "oversize": path.write_bytes(b"%PDF-" + b"x" * MAX_DOCUMENT_BYTES)
    elif case == "modified": path.write_bytes(b"%PDF-1.7\nchanged fixture\n%%EOF")
    async def scenario():
        async with Client(create_server(mode="mock", adapter=MockDepartmentAdapter(document=path))) as client:
            result = await client.call_tool("get_form_document", {"form_id": "demo_tin_registration"})
            assert result.is_error
            assert result.structured_content["error"]["code"] == expected
            assert not any(item.type == "resource_link" for item in result.content)
            assert "private-test-document" not in result.model_dump_json()
            with pytest.raises(MCPError): await client.read_resource(DOCUMENT_URI)
    run(scenario())


def test_unknown_and_private_tools_are_not_exposed():
    async def scenario():
        async with Client(create_server(mode="mock")) as client:
            for name in ("get_citizen_profile", "save_application_draft", "unknown_tool"):
                with pytest.raises(MCPError):
                    await client.call_tool(name, {})
    run(scenario())


def test_adapter_results_are_independent():
    async def scenario():
        adapter = MockDepartmentAdapter()
        first = await adapter.get_form("demo_tin_registration")
        first.fields[0].name = "changed"
        second = await adapter.get_form("demo_tin_registration")
        assert second.fields[0].name == "full_name"
        with pytest.raises(DepartmentError):
            await adapter.get_form("missing_form")
    run(scenario())


@pytest.mark.parametrize("mode", ["", "production", "http"])
def test_mock_mode_must_be_explicit(mode):
    with pytest.raises(ValueError): create_server(mode=mode)


@pytest.mark.parametrize("error,expected", [
    (DepartmentError("form_not_found"), "form_not_found"),
    (DepartmentError("department_unavailable"), "department_unavailable"),
    (DepartmentError("sensitive-backend-detail"), "department_unavailable"),
    (RuntimeError("sensitive-backend-detail"), "department_unavailable"),
    (TimeoutError("sensitive-backend-detail"), "department_timeout"),
])
def test_backend_errors_have_safe_structured_results(error, expected):
    class FailedBackend(MockDepartmentAdapter):
        async def get_form(self, form_id): raise error
    async def scenario():
        async with Client(create_server(mode="mock", adapter=FailedBackend())) as client:
            reply = await client.call_tool("get_application_form", {"form_id": "demo_tin_registration"})
            assert reply.is_error
            assert reply.structured_content["error"]["code"] == expected
            assert "sensitive-backend-detail" not in reply.model_dump_json()
    run(scenario())


def test_tool_deadline_cancels_backend_work(monkeypatch):
    monkeypatch.setattr("server.TOOL_TIMEOUT_SECONDS", 0.01)
    stopped = []
    class SlowBackend(MockDepartmentAdapter):
        async def get_form(self, form_id):
            try: await asyncio.sleep(30)
            finally: stopped.append(True)
    async def scenario():
        async with Client(create_server(mode="mock", adapter=SlowBackend())) as client:
            reply = await client.call_tool("get_application_form", {"form_id": "demo_tin_registration"})
            assert reply.is_error
            assert reply.structured_content["error"]["code"] == "department_timeout"
            assert stopped == [True]
    run(scenario())
