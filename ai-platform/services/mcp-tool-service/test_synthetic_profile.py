"""Fabricated identity/consent policy tests; no JWT or live backend validation."""
import asyncio
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest
from mcp import Client

from server import create_server
from synthetic_profile import (
    FORM_ID, FORM_VERSION, PROFILE_FIELDS, InMemorySyntheticProfiles,
    PrivateAccessError, SyntheticConsent, SyntheticContext, SyntheticIdentity,
    SyntheticProfileAdapter, SyntheticProfileRecord, UnavailableCitizenFeatures,
)


NOW = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
ISSUER = "https://identity.example.test/realms/synthetic"


def run(coro):
    return asyncio.run(coro)


def context_for(account="a", fields=PROFILE_FIELDS):
    subject = "synthetic-account-" + account
    expiry = NOW + timedelta(minutes=1)
    return SyntheticContext(
        SyntheticIdentity(ISSUER, subject, expiry),
        SyntheticConsent(ISSUER, subject, FORM_ID, FORM_VERSION, frozenset(fields), expiry),
    )


class ObservedStore(InMemorySyntheticProfiles):
    def __init__(self):
        super().__init__()
        self.reads = []

    async def read(self, issuer, subject):
        self.reads.append((issuer, subject))
        await asyncio.sleep(0)
        return await super().read(issuer, subject)


def adapter(store=None, clock=lambda: NOW):
    return SyntheticProfileAdapter(mode="synthetic-test", store=store, clock=clock)


def test_two_accounts_receive_only_their_own_projected_fields():
    async def scenario():
        store = ObservedStore()
        service = adapter(store)
        a = await service.get_citizen_profile(FORM_ID, context=context_for("a"))
        b = await service.get_citizen_profile(FORM_ID, context=context_for("b"))
        assert a.fields["full_name"].value == "Synthetic Citizen A"
        assert b.fields["full_name"].value == "Synthetic Citizen B"
        assert a.fields["nic_number"].value == "SYNTHETIC-NIC-A"
        assert b.fields["nic_number"].value == "SYNTHETIC-NIC-B"
        assert a.fields["email"].source == "synthetic_verified_email"
        assert a.fields["date_of_birth"].source == "synthetic_profile_details"
        assert a.synthetic is True and a.official_submission_supported is False
        assert a.profile_revision == 1 and b.profile_revision == 2
        assert b.missing_fields == ["date_of_birth"]
        assert "date_of_birth" not in b.fields
        assert store.reads == [(ISSUER, "synthetic-account-a"), (ISSUER, "synthetic-account-b")]
        body = a.model_dump_json()
        for excluded in ["mobile_number", "address", "subject", "issuer", "SYNTHETIC-MOBILE", "SYNTHETIC-ADDRESS"]:
            assert excluded not in body
    run(scenario())


@pytest.mark.parametrize("owner,other", [("a", "b"), ("b", "a")])
def test_other_accounts_consent_cannot_select_their_profile(owner, other):
    async def scenario():
        store = ObservedStore()
        forged = replace(context_for(owner), consent=context_for(other).consent)
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(FORM_ID, context=forged)
        assert error.value.code == "permission_denied"
        assert store.reads == []
    run(scenario())


@pytest.mark.parametrize("context", [None, SyntheticContext(None, None), {"subject": "synthetic-account-a"}])
def test_missing_or_plain_dictionary_identity_is_rejected(context):
    async def scenario():
        store = ObservedStore()
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(FORM_ID, context=context)
        assert error.value.code == "authentication_required"
        assert store.reads == []
    run(scenario())


@pytest.mark.parametrize("changes", [
    {"issuer": ""}, {"subject": ""}, {"expires_at": NOW},
    {"expires_at": NOW - timedelta(seconds=1)}, {"expires_at": NOW.replace(tzinfo=None)},
    {"roles": frozenset({"administrator"})}, {"email_verified": False},
])
def test_invalid_synthetic_identity_fails_before_store(changes):
    async def scenario():
        store = ObservedStore()
        context = context_for()
        context = replace(context, identity=replace(context.identity, **changes))
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(FORM_ID, context=context)
        assert error.value.code == "authentication_required"
        assert store.reads == []
    run(scenario())


@pytest.mark.parametrize("changes", [
    {"issuer": "https://different.example.test"}, {"subject": "other"},
    {"expires_at": NOW}, {"expires_at": NOW - timedelta(seconds=1)},
    {"expires_at": NOW.replace(tzinfo=None)}, {"revoked": True},
    {"audience": "other-service"}, {"scopes": frozenset({"draft:write"})},
    {"form_id": "another_form"}, {"form_version": "2.0"},
    {"fields": frozenset()}, {"fields": frozenset({"password"})},
    {"fields": frozenset({"full_name", "address"})},
])
def test_invalid_consent_fails_before_store(changes):
    async def scenario():
        store = ObservedStore()
        context = context_for()
        context = replace(context, consent=replace(context.consent, **changes))
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(FORM_ID, context=context)
        assert error.value.code == "permission_denied"
        assert store.reads == []
    run(scenario())


def test_missing_consent_is_not_implicit_permission():
    async def scenario():
        store = ObservedStore()
        context = replace(context_for(), consent=None)
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(FORM_ID, context=context)
        assert error.value.code == "permission_denied"
        assert store.reads == []
    run(scenario())


def test_only_consented_fields_are_returned_including_sensitive_nic():
    async def scenario():
        result = await adapter().get_citizen_profile(FORM_ID, context=context_for(fields={"full_name", "email"}))
        assert set(result.fields) == {"full_name", "email"}
        assert result.withheld_fields == ["nic_number", "date_of_birth"]
        assert result.missing_fields == []
        assert "SYNTHETIC-NIC" not in result.model_dump_json()
    run(scenario())


@pytest.mark.parametrize("form_id", ["other", "../private", "https://example.test", 123])
def test_unknown_form_does_not_reach_store(form_id):
    async def scenario():
        store = ObservedStore()
        with pytest.raises(PrivateAccessError) as error:
            await adapter(store).get_citizen_profile(form_id, context=context_for())
        assert error.value.code == "invalid_arguments"
        assert store.reads == []
    run(scenario())


@pytest.mark.parametrize("injected", [{"citizen_id": "b"}, {"subject": "b"}, {"url": "http://example.test"}, {"consent": True}])
def test_caller_cannot_add_identity_or_consent_arguments(injected):
    async def scenario():
        store = ObservedStore()
        with pytest.raises(TypeError):
            await adapter(store).get_citizen_profile(FORM_ID, context=context_for(), **injected)
        assert store.reads == []
    run(scenario())


def test_same_subject_in_another_issuer_does_not_match_an_account():
    async def scenario():
        context = context_for()
        context = SyntheticContext(replace(context.identity, issuer="https://other.example.test"),
                                   replace(context.consent, issuer="https://other.example.test"))
        with pytest.raises(PrivateAccessError) as error:
            await adapter().get_citizen_profile(FORM_ID, context=context)
        assert error.value.code == "profile_unavailable"
    run(scenario())


def test_backend_cannot_return_another_owner_record():
    class WrongOwner(InMemorySyntheticProfiles):
        async def read(self, issuer, subject):
            return await super().read(issuer, "synthetic-account-b")
    async def scenario():
        with pytest.raises(PrivateAccessError) as error:
            await adapter(WrongOwner()).get_citizen_profile(FORM_ID, context=context_for("a"))
        assert error.value.code == "profile_unavailable"
    run(scenario())


def test_store_failure_has_no_private_error_text():
    class Broken:
        async def read(self, issuer, subject):
            raise RuntimeError("PRIVATE_IDENTITY_OR_CREDENTIALS")
    async def scenario():
        with pytest.raises(PrivateAccessError) as error:
            await adapter(Broken()).get_citizen_profile(FORM_ID, context=context_for())
        assert str(error.value) == "profile_unavailable"
        assert error.value.__suppress_context__
    run(scenario())


def test_expiry_during_store_read_blocks_result():
    times = iter([NOW, NOW + timedelta(minutes=2)])
    async def scenario():
        with pytest.raises(PrivateAccessError) as error:
            await adapter(clock=lambda: next(times)).get_citizen_profile(FORM_ID, context=context_for())
        assert error.value.code == "authentication_required"
    run(scenario())


def test_concurrent_reads_do_not_share_identity_or_response_objects():
    async def scenario():
        service = adapter(ObservedStore())
        contexts = [context_for("a" if index % 2 == 0 else "b") for index in range(20)]
        replies = await asyncio.gather(*(service.get_citizen_profile(FORM_ID, context=c) for c in contexts))
        for index, reply in enumerate(replies):
            assert reply.fields["full_name"].value == ("Synthetic Citizen A" if index % 2 == 0 else "Synthetic Citizen B")
        replies[0].fields["full_name"].value = "CHANGED TEST RESPONSE"
        assert replies[2].fields["full_name"].value == "Synthetic Citizen A"
        fresh = await service.get_citizen_profile(FORM_ID, context=context_for("a"))
        assert fresh.fields["full_name"].value == "Synthetic Citizen A"
    run(scenario())


def test_context_is_immutable_and_hides_identity_in_repr():
    context = context_for()
    with pytest.raises(FrozenInstanceError):
        context.identity.subject = "other"
    original = {"full_name"}
    grant = replace(context.consent, fields=original)
    original.add("nic_number")
    assert grant.fields == frozenset({"full_name"})
    assert ISSUER not in repr(context.identity)
    assert "synthetic-account-a" not in repr(context)
    assert "synthetic-account-a" not in repr(context.consent)


@pytest.mark.parametrize("mode", ["", "mock", "production", "http"])
def test_explicit_test_mode_required(mode):
    with pytest.raises(ValueError):
        SyntheticProfileAdapter(mode=mode)


@pytest.mark.parametrize("operation", ["documents", "save", "get"])
def test_unavailable_document_and_draft_placeholders_never_report_success(operation):
    async def scenario():
        service = UnavailableCitizenFeatures()
        with pytest.raises(PrivateAccessError) as error:
            if operation == "documents":
                await service.get_citizen_documents(FORM_ID, context=context_for())
            elif operation == "save":
                await service.save_application_draft({"full_name": "SYNTHETIC"}, context=context_for())
            else:
                await service.get_application_draft("synthetic-draft-id", context=context_for())
        assert error.value.code == "feature_not_available"
    run(scenario())


def test_default_mcp_discovery_remains_four_department_tools():
    async def scenario():
        async with Client(create_server(mode="mock")) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert names == {"list_department_services", "get_application_form", "get_required_documents", "get_form_document"}
    run(scenario())
