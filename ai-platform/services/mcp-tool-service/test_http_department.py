"""HTTP adapter contract/failure tests; MockTransport opens no network sockets."""
import asyncio
import base64
import hashlib
import json

import httpx2 as httpx
import pytest
from mcp import Client

from department import DOCUMENT_URI, DepartmentError
from http_department import FORM_ID, HttpDepartmentAdapter, validate_base_url
from mock_http_department import MockDepartmentHTTP
from server import create_server


def run(coro):
    return asyncio.run(coro)


def test_all_four_tools_and_pdf_use_http_adapter():
    async def scenario():
        backend = MockDepartmentHTTP()
        async with HttpDepartmentAdapter("https://department.example.test", transport=backend.transport()) as adapter:
            async with Client(create_server(mode="mock", adapter=adapter)) as client:
                tools = (await client.list_tools()).tools
                assert len(tools) == 4
                for name, arguments in [
                    ("list_department_services", {}),
                    ("get_application_form", {"form_id": FORM_ID}),
                    ("get_required_documents", {"form_id": FORM_ID}),
                    ("get_form_document", {"form_id": FORM_ID}),
                ]:
                    result = await client.call_tool(name, arguments)
                    assert not result.is_error
                    assert result.structured_content["data_source"] == "department_http"
                    assert result.structured_content["synthetic"] is True
                    assert result.structured_content["official_submission_supported"] is False
                document = base64.b64decode((await client.read_resource(DOCUMENT_URI)).contents[0].blob)
                assert len(document) == result.structured_content["size_bytes"]
                assert hashlib.sha256(document).hexdigest() == result.structured_content["sha256"]
        assert {path for _, path in backend.requests} == {
            "/services", f"/forms/{FORM_ID}", f"/forms/{FORM_ID}/requirements", f"/forms/{FORM_ID}/document",
        }
        assert all(method == "GET" for method, _ in backend.requests)
    run(scenario())


@pytest.mark.parametrize("arguments", [
    {"form_id": "../private"}, {"form_id": FORM_ID, "citizen_id": "other"},
    {"form_id": FORM_ID, "url": "https://elsewhere.test"},
])
def test_invalid_tool_arguments_never_reach_http(arguments):
    async def scenario():
        backend = MockDepartmentHTTP()
        async with HttpDepartmentAdapter("https://department.example.test", transport=backend.transport()) as adapter:
            async with Client(create_server(mode="mock", adapter=adapter)) as client:
                result = await client.call_tool("get_application_form", arguments)
                assert result.is_error
                assert result.structured_content["error"]["code"] == "invalid_arguments"
        assert backend.requests == []
    run(scenario())


@pytest.mark.parametrize("url", [
    "ftp://department.test", "https://user:password@department.test",
    "https://department.test/path", "https://department.test?token=x",
    "https://department.test/#fragment", "http://department.test", "http://172.19.0.1",
    "https://department.test/ bad", "", "file:///private",
])
def test_invalid_configured_origins_are_rejected(url):
    with pytest.raises(ValueError):
        validate_base_url(url)


@pytest.mark.parametrize("url", ["https://department.example.test", "http://127.0.0.1:8021", "http://localhost:8021"])
def test_valid_configured_origins(url):
    assert validate_base_url(url).endswith("/")


@pytest.mark.parametrize("timeout", [0, -1, 6, float("inf"), float("nan")])
def test_invalid_timeouts(timeout):
    with pytest.raises(ValueError):
        HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(lambda _: httpx.Response(200)), timeout_seconds=timeout)


def test_no_implicit_network_transport():
    with pytest.raises(ValueError):
        HttpDepartmentAdapter("https://department.test", transport=None)


@pytest.mark.parametrize("status,code", [
    (404, "form_not_found"), (401, "department_access_denied"),
    (403, "department_access_denied"), (429, "department_rate_limited"),
    (302, "department_redirect_refused"), (503, "department_unavailable"),
    (400, "invalid_department_response"),
])
def test_http_errors_are_safe_with_no_retry_or_fixture_fallback(status, code):
    async def scenario():
        seen = []
        def handle(request):
            seen.append(request)
            return httpx.Response(status, text="PRIVATE_BACKEND_DETAIL", headers={"Location": "http://169.254.169.254/private"})
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle)) as adapter:
            async with Client(create_server(mode="mock", adapter=adapter)) as client:
                result = await client.call_tool("list_department_services", {})
                assert result.is_error
                assert result.structured_content["error"]["code"] == code
                assert "PRIVATE_BACKEND_DETAIL" not in str(result)
        assert len(seen) == 1
        assert seen[0].url.host == "department.test"
        assert "authorization" not in seen[0].headers and "cookie" not in seen[0].headers
    run(scenario())


@pytest.mark.parametrize("body,headers,code", [
    (b"not json", {"Content-Type": "application/json"}, "invalid_department_response"),
    (b'{"services":[],"services":[]}', {"Content-Type": "application/json"}, "invalid_department_response"),
    (b"\xff", {"Content-Type": "application/json"}, "invalid_department_response"),
    (b'{"services":[]}', {"Content-Type": "text/html"}, "invalid_department_response"),
    (b'{"services":[],"private":"x"}', {"Content-Type": "application/json"}, "invalid_department_response"),
    (b"{}", {"Content-Type": "application/json"}, "invalid_department_response"),
    (b"{}", {"Content-Type": "application/json", "Content-Length": "65537"}, "department_response_too_large"),
    (b" " * 65537, {"Content-Type": "application/json"}, "department_response_too_large"),
    (b"{}", {"Content-Type": "application/json", "Content-Length": "bad"}, "invalid_department_response"),
    (b"{}", {"Content-Type": "application/json", "Content-Length": "1"}, "invalid_department_response"),
])
def test_invalid_json_and_response_sizes(body, headers, code):
    async def scenario():
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body, headers=headers))) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.list_services()
            assert error.value.code == code
    run(scenario())


@pytest.mark.parametrize("change", ["version", "form_id", "extra", "duplicate_fields", "missing_document"])
def test_form_contract_validation(change):
    async def scenario():
        backend = MockDepartmentHTTP()
        async def handle(request):
            response = await backend.handle(request)
            body = json.loads(response.content)
            if change == "version": body["version"] = "2.0"
            if change == "form_id": body["form_id"] = "other"
            if change == "extra": body["citizen_id"] = "other"
            if change == "duplicate_fields": body["fields"].append(body["fields"][0])
            if change == "missing_document": del body["form_document"]
            return httpx.Response(200, json=body)
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle)) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.get_form(FORM_ID)
            assert error.value.code == "invalid_department_response"
    run(scenario())


def test_wrong_form_rejected_without_request():
    async def scenario():
        backend = MockDepartmentHTTP()
        async with HttpDepartmentAdapter("https://department.test", transport=backend.transport()) as adapter:
            with pytest.raises(DepartmentError):
                await adapter.get_form("../../private")
        assert backend.requests == []
    run(scenario())


@pytest.mark.parametrize("kind", ["timeout", "connect", "cancel"])
def test_connection_failures_and_deadline(kind):
    async def scenario():
        cancelled = False
        async def handle(request):
            nonlocal cancelled
            if kind == "timeout": raise httpx.ReadTimeout("PRIVATE_DETAIL", request=request)
            if kind == "connect": raise httpx.ConnectError("PRIVATE_DETAIL", request=request)
            try:
                await asyncio.sleep(10)
            finally:
                cancelled = True
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle), timeout_seconds=0.01) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.list_services()
            assert error.value.code == ("department_unavailable" if kind == "connect" else "department_timeout")
            assert "PRIVATE_DETAIL" not in str(error.value)
        if kind == "cancel": assert cancelled
    run(scenario())


@pytest.mark.parametrize("change,code", [
    ("mime", "invalid_form_document"), ("magic", "invalid_form_document"),
    ("hash", "form_document_version_mismatch"), ("size", "form_document_too_large"),
])
def test_pdf_integrity_and_size(change, code):
    async def scenario():
        backend = MockDepartmentHTTP()
        async def handle(request):
            if not request.url.path.endswith("/document"):
                return await backend.handle(request)
            payload = backend.document.read_bytes()
            if change == "magic": payload = b"not PDF"
            if change == "hash": payload = payload.replace(b"%PDF-", b"%PDF-X", 1)
            if change == "size": payload = b"%PDF-" + b" " * 65536
            return httpx.Response(200, content=payload, headers={"Content-Type": "text/html" if change == "mime" else "application/pdf"})
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle)) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.get_form_document(FORM_ID)
            assert error.value.code == code
    run(scenario())


def test_same_form_version_cannot_change_document_hash():
    async def scenario():
        backend = MockDepartmentHTTP()
        async with HttpDepartmentAdapter("https://department.test", transport=backend.transport()) as adapter:
            await adapter.get_form(FORM_ID)
            backend.form.form_document.sha256 = "0" * 64
            with pytest.raises(DepartmentError) as error:
                await adapter.get_form(FORM_ID)
            assert error.value.code == "form_document_version_mismatch"
    run(scenario())


def test_chunked_response_is_bounded_without_content_length():
    class LargeStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(17):
                yield b" " * 4096

    async def scenario():
        def handle(request):
            return httpx.Response(200, stream=LargeStream(), headers={"Content-Type": "application/json"})
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle)) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.list_services()
            assert error.value.code == "department_response_too_large"
    run(scenario())


@pytest.mark.parametrize("change", ["version", "optional", "duplicate"])
def test_invalid_requirements_are_rejected(change):
    async def scenario():
        backend = MockDepartmentHTTP()
        async def handle(request):
            body = json.loads((await backend.handle(request)).content)
            if change == "version": body["version"] = "2.0"
            if change == "optional": body["required_documents"][0]["required"] = False
            if change == "duplicate": body["required_documents"] *= 2
            return httpx.Response(200, json=body)
        async with HttpDepartmentAdapter("https://department.test", transport=httpx.MockTransport(handle)) as adapter:
            with pytest.raises(DepartmentError) as error:
                await adapter.get_requirements(FORM_ID)
            assert error.value.code == "invalid_department_response"
    run(scenario())
