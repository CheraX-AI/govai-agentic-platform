"""Check the citizen tools in memory: tool list, strict inputs, ticket handling and error codes."""

import asyncio
import json

import pytest
from mcp import Client

from govai_mcp.adapters.core.base import CoreError
from govai_mcp.models.citizen import CitizenProfile, DraftResult, DraftReview, FieldValue
from govai_mcp.server import create_server
from govai_mcp.tools import citizen

TICKET = "ticket-synthetic-123"
DRAFT_ID = "123e4567-e89b-42d3-a456-426614174000"
DEPARTMENT_TOOLS = {"list_department_services", "get_application_form", "get_required_documents", "get_form_document"}
CITIZEN_TOOLS = {"get_citizen_profile", "get_citizen_documents", "save_application_draft", "get_application_draft", "review_application_draft"}
IDENTITY_WORDS = ("citizen", "subject", "owner", "issuer", "ticket")


class FakeDepartment:
    """A department adapter whose methods are never expected to run."""

    async def list_services(self):
        raise NotImplementedError

    async def get_form(self, form_id):
        raise NotImplementedError

    async def get_requirements(self, form_id):
        raise NotImplementedError

    async def get_form_document(self, form_id):
        raise NotImplementedError

    async def read_form_document(self, form_id, version=None):
        raise NotImplementedError


class FakeCore:
    """Records each call and returns the canned reply, or raises the given error."""

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    async def get_profile(self, ticket, request_id=None):
        return self.record("get_profile", (ticket, request_id), CitizenProfile(fields={"full_name": FieldValue(value="Test Citizen", source="document")}))

    async def get_documents(self, ticket, request_id=None):
        raise NotImplementedError

    async def save_draft(self, ticket, body, request_id=None):
        return self.record("save_draft", (ticket, body), DraftResult(draft_id=DRAFT_ID, status="incomplete", validation_errors=[]))

    async def get_draft(self, ticket, draft_id, request_id=None):
        return self.record("get_draft", (ticket, draft_id), None)

    async def review_draft(self, ticket, draft_id, request_id=None):
        return self.record("review_draft", (ticket, draft_id), DraftReview(draft_id=draft_id, status="reviewed"))

    async def aclose(self):
        return None

    def record(self, name, arguments, reply):
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return reply


def run_with_client(core, scenario):
    async def main():
        server = create_server(adapter=FakeDepartment(), core=core)
        async with Client(server) as client:
            return await scenario(client)

    return asyncio.run(main())


def use_ticket(monkeypatch):
    monkeypatch.setattr(citizen, "read_ticket", lambda ctx: TICKET)


def test_citizen_tools_exist_only_with_core():
    async def names(client):
        listed = await client.list_tools()
        return {tool.name for tool in listed.tools}

    assert run_with_client(None, names) == DEPARTMENT_TOOLS
    assert run_with_client(FakeCore(), names) == DEPARTMENT_TOOLS | CITIZEN_TOOLS


def test_no_citizen_tool_takes_an_identity_argument():
    async def schemas(client):
        listed = await client.list_tools()
        return [tool for tool in listed.tools if tool.name in CITIZEN_TOOLS]

    for tool in run_with_client(FakeCore(), schemas):
        for name in tool.input_schema.get("properties", {}):
            for word in IDENTITY_WORDS:
                assert word not in name.lower()


def test_call_without_a_ticket_is_refused_and_core_is_not_called():
    core = FakeCore()

    async def call(client):
        return await client.call_tool("get_citizen_profile", {})

    result = run_with_client(core, call)

    assert result.is_error
    assert result.structured_content["error"]["code"] == "citizen_ticket_missing"
    assert core.calls == []


def test_profile_returns_structured_content(monkeypatch):
    use_ticket(monkeypatch)
    core = FakeCore()

    async def call(client):
        return await client.call_tool("get_citizen_profile", {})

    result = run_with_client(core, call)

    assert not result.is_error
    assert result.structured_content == {"fields": {"full_name": {"value": "Test Citizen", "source": "document"}}}
    assert core.calls[0][1][0] == TICKET


def test_save_sends_the_exact_body_and_adds_the_draft_id_only_when_given(monkeypatch):
    use_ticket(monkeypatch)
    core = FakeCore()
    arguments = {
        "form_id": "f1",
        "form_version": "1.0",
        "field_values": {"email": {"value": "a@example.test", "source": "citizen_input"}},
        "missing_fields": ["phone"],
    }

    async def call(client):
        first = await client.call_tool("save_application_draft", arguments)
        second = await client.call_tool("save_application_draft", {**arguments, "draft_id": DRAFT_ID})
        return first, second

    first, second = run_with_client(core, call)

    expected = {
        "form_id": "f1",
        "form_version": "1.0",
        "field_values": {"email": {"value": "a@example.test", "source": "citizen_input"}},
        "missing_fields": ["phone"],
    }
    assert core.calls[0][1][1] == expected
    assert core.calls[1][1][1] == {**expected, "draft_id": DRAFT_ID}
    assert first.structured_content["draft_id"] == DRAFT_ID
    assert json.loads(second.content[0].text)["status"] == "incomplete"


def test_core_error_code_is_passed_on(monkeypatch):
    use_ticket(monkeypatch)
    core = FakeCore(error=CoreError("draft_not_found"))

    async def call(client):
        return await client.call_tool("get_application_draft", {"draft_id": DRAFT_ID})

    result = run_with_client(core, call)

    assert result.is_error
    assert result.structured_content["error"]["code"] == "draft_not_found"


def test_extra_argument_is_refused(monkeypatch):
    use_ticket(monkeypatch)
    core = FakeCore()

    async def call(client):
        return await client.call_tool("get_citizen_profile", {"citizen_id": "someone"})

    result = run_with_client(core, call)

    assert result.is_error
    assert result.structured_content["error"]["code"] == "invalid_arguments"
    assert core.calls == []


def test_review_passes_the_draft_id_and_returns_reviewed(monkeypatch):
    use_ticket(monkeypatch)
    core = FakeCore()

    async def scenario(client):
        return await client.call_tool("review_application_draft", {"draft_id": DRAFT_ID})

    result = run_with_client(core, scenario)

    assert core.calls == [("review_draft", (TICKET, DRAFT_ID))]
    assert result.structured_content["status"] == "reviewed"
