"""Check the core adapter against a mock transport: headers, status mapping and response limits."""

import asyncio
import json

import httpx2 as httpx
import pytest

from govai_mcp.adapters.core.base import CoreError
from govai_mcp.adapters.core.http import HttpCoreAdapter
from govai_mcp.adapters.department.pins import MAX_JSON_BYTES

TOKEN = "t" * 40
TICKET = "ticket-synthetic-123"
DRAFT_ID = "123e4567-e89b-42d3-a456-426614174000"
ORIGIN = "https://core.example.test:5002"


def json_reply(body, status=200, headers=None):
    reply = httpx.Response(status, content=json.dumps(body).encode(), headers=headers or {})
    reply.headers["content-type"] = "application/json"
    return reply


def make_adapter(handler, base_url=ORIGIN, token=TOKEN):
    return HttpCoreAdapter(base_url, transport=httpx.MockTransport(handler), token=token)


def run_call(adapter, call):
    async def scenario():
        try:
            return await call(adapter)
        finally:
            await adapter.aclose()

    return asyncio.run(scenario())


def error_code(handler, call):
    with pytest.raises(CoreError) as caught:
        run_call(make_adapter(handler), call)
    return caught.value.code


def profile_call(adapter):
    return adapter.get_profile(TICKET, "req-1")


def test_get_sends_bearer_ticket_and_request_id_without_a_body():
    seen = []

    def handler(request):
        seen.append(request)
        return json_reply({"fields": {"full_name": {"value": "Test Citizen", "source": "document"}}})

    profile = run_call(make_adapter(handler), profile_call)

    request = seen[0]
    assert request.method == "GET"
    assert request.url.path == "/internal/v1/profile"
    assert request.headers["authorization"] == "Bearer " + TOKEN
    assert request.headers["x-govai-citizen-ticket"] == TICKET
    assert request.headers["x-request-id"] == "req-1"
    assert request.content == b""
    assert profile.fields["full_name"].source == "document"


def test_documents_parse():
    body = {"documents": [{"document_id": DRAFT_ID, "document_type": "nic", "review_status": "confirmed"}]}

    documents = run_call(make_adapter(lambda request: json_reply(body)), lambda a: a.get_documents(TICKET))

    assert documents.documents[0].review_status == "confirmed"


def test_save_draft_puts_the_json_body():
    seen = []

    def handler(request):
        seen.append(request)
        return json_reply({"draft_id": DRAFT_ID, "status": "incomplete", "validation_errors": []})

    body = {"form_id": "f1", "form_version": "1.0", "field_values": {}, "missing_fields": ["email"]}
    result = run_call(make_adapter(handler), lambda a: a.save_draft(TICKET, body))

    assert seen[0].method == "PUT"
    assert seen[0].url.path == "/internal/v1/drafts"
    assert seen[0].headers["content-type"] == "application/json"
    assert json.loads(seen[0].content) == body
    assert result.draft_id == DRAFT_ID


def test_get_draft_parses():
    body = {
        "draft_id": DRAFT_ID,
        "form_id": "f1",
        "form_version": "1.0",
        "status": "incomplete",
        "field_values": {"email": {"value": "a@example.test", "source": "citizen_input"}},
        "missing_fields": [],
    }
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return json_reply(body)

    draft = run_call(make_adapter(handler), lambda a: a.get_draft(TICKET, DRAFT_ID))

    assert seen == [f"/internal/v1/drafts/{DRAFT_ID}"]
    assert draft.field_values["email"].value == "a@example.test"


def test_unauthorised_is_access_denied():
    assert error_code(lambda request: json_reply({}, 401), profile_call) == "core_access_denied"


def test_not_found_is_unavailable_for_the_profile_and_missing_for_a_draft():
    assert error_code(lambda request: json_reply({}, 404), profile_call) == "core_unavailable"
    assert error_code(lambda request: json_reply({}, 404), lambda a: a.get_draft(TICKET, DRAFT_ID)) == "draft_not_found"


def test_conflict_server_error_and_redirect_are_mapped():
    assert error_code(lambda request: json_reply({}, 409), profile_call) == "draft_conflict"
    assert error_code(lambda request: json_reply({}, 500), profile_call) == "core_unavailable"
    assert error_code(lambda request: httpx.Response(302, headers={"location": "https://other.example.test"}), profile_call) == "core_redirect_refused"


def test_wrong_media_type_duplicate_keys_and_list_bodies_are_invalid():
    wrong_media = httpx.Response(200, content=b"{}", headers={"content-type": "text/plain"})
    duplicate = httpx.Response(200, content=b'{"fields": {}, "fields": {}}', headers={"content-type": "application/json"})
    assert error_code(lambda request: wrong_media, profile_call) == "invalid_core_response"
    assert error_code(lambda request: duplicate, profile_call) == "invalid_core_response"
    assert error_code(lambda request: json_reply([]), profile_call) == "invalid_core_response"
    assert error_code(lambda request: json_reply({"unknown": 1}), profile_call) == "invalid_core_response"


def test_oversize_reply_is_refused():
    big = {"fields": {}, "padding": "x" * (MAX_JSON_BYTES + 10)}
    assert error_code(lambda request: json_reply(big), profile_call) == "core_response_too_large"


def test_bad_draft_id_makes_no_request():
    seen = []

    def handler(request):
        seen.append(request)
        return json_reply({})

    with pytest.raises(CoreError) as caught:
        run_call(make_adapter(handler), lambda a: a.get_draft(TICKET, "../profile"))

    assert caught.value.code == "draft_not_found"
    assert seen == []


def test_connection_failure_is_unavailable():
    def handler(request):
        raise httpx.ConnectError("synthetic")

    assert error_code(handler, profile_call) == "core_unavailable"


def test_invalid_token_or_plain_http_origin_is_refused():
    handler = lambda request: json_reply({})
    with pytest.raises(ValueError):
        make_adapter(handler, token="short")
    with pytest.raises(ValueError):
        make_adapter(handler, token="has space " + "t" * 40)
    with pytest.raises(ValueError):
        make_adapter(handler, base_url="http://core.example.test:5002")


def test_review_draft_posts_to_the_review_route():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return json_reply({"draft_id": DRAFT_ID, "status": "reviewed"})

    result = run_call(make_adapter(handler), lambda a: a.review_draft(TICKET, DRAFT_ID))

    assert seen == [("POST", f"/internal/v1/drafts/{DRAFT_ID}/review")]
    assert result.status == "reviewed"


def test_review_of_an_unready_draft_is_a_conflict():
    assert error_code(lambda request: json_reply({}, 409), lambda a: a.review_draft(TICKET, DRAFT_ID)) == "draft_conflict"


def test_bad_review_id_makes_no_request():
    seen = []

    def handler(request):
        seen.append(request)
        return json_reply({})

    with pytest.raises(CoreError) as caught:
        run_call(make_adapter(handler), lambda a: a.review_draft(TICKET, "../profile"))

    assert caught.value.code == "draft_not_found"
    assert seen == []
