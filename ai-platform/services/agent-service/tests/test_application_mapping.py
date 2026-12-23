"""Tests for app/agents/application_agent/mapping.py: pure form-to-profile mapping."""

from application_fakes import (
    FORM_ID,
    make_document_profile,
    make_documents,
    make_draft,
    make_form,
    make_profile,
    make_required,
)

from app.agents.application_agent.answers import check_value
from app.agents.application_agent.mapping import (
    draft_values,
    map_form,
    missing_documents,
    pending_form_fields,
    saved_input,
    unanswered_fields,
    unconfirmed_documents,
)
from app.agents.application_agent.schemas import FieldMapping, FormField


def names_of(fields):

    names = []
    for field in fields:
        names.append(field.name)

    return names


def field(name, source="citizen_input", required=True, field_type="string"):

    item = FormField(name=name, label=name, type=field_type, required=required, source=source)

    return item


# map_form

def test_full_profile_fills_identity_and_asks_only_the_email():

    mapping = map_form(make_form(), make_profile())

    assert sorted(mapping.filled) == ["date_of_birth", "full_name", "nic_number"]
    assert names_of(mapping.missing_input) == ["email"]
    assert mapping.missing_profile == []


def test_profile_without_nic_is_missing_profile():

    mapping = map_form(make_form(), make_profile(nic_number=None))

    assert mapping.missing_profile == ["nic_number"]


def test_typed_value_never_fills_an_identity_field():

    profile = make_profile()
    profile.fields["nic_number"] = profile.fields["nic_number"].model_copy(update={"source": "citizen_input"})

    mapping = map_form(make_form(), profile)

    assert mapping.missing_profile == ["nic_number"]
    assert "nic_number" not in mapping.filled


def test_missing_account_field_is_askable():

    form = make_form(fields=[field("email", source="account")])

    mapping = map_form(form, make_profile())

    assert names_of(mapping.missing_input) == ["email"]
    assert mapping.missing_profile == []


def test_missing_optional_profile_field_goes_nowhere():

    form = make_form(fields=[field("full_name", source="profile", required=False)])

    mapping = map_form(form, make_profile(full_name=None))

    assert mapping.missing_input == []
    assert mapping.missing_profile == []
    assert mapping.filled == {}


# unconfirmed_documents

def test_pending_document_is_unconfirmed():

    assert unconfirmed_documents(make_required(), make_documents(status="pending")) == ["nic"]


def test_confirmed_document_is_not_listed():

    assert unconfirmed_documents(make_required(), make_documents()) == []


def test_same_type_twice_is_listed_once():

    required = make_required(("nic", "nic"))

    assert unconfirmed_documents(required, []) == ["nic"]


def test_unconfirmed_documents_keep_the_required_order():

    required = make_required(("nic", "birth_certificate"))

    assert unconfirmed_documents(required, []) == ["nic", "birth_certificate"]


def test_document_value_fills_profile_and_typed_fields():

    fields = [field("full_name", source="profile"), field("nic_number", source="citizen_input")]

    mapping = map_form(make_form(fields=fields), make_document_profile())

    assert sorted(mapping.filled) == ["full_name", "nic_number"]
    assert mapping.filled["nic_number"].source == "document"
    assert mapping.missing_input == []


def test_document_value_never_fills_an_account_field():

    mapping = map_form(make_form(fields=[field("full_name", source="account")]), make_document_profile())

    assert mapping.filled == {}
    assert names_of(mapping.missing_input) == ["full_name"]


def test_missing_documents_keep_form_order_once_per_type():

    required = make_required(("nic", "birth_certificate", "nic"))

    missing = missing_documents(required, make_documents(types=("birth_certificate",)))

    assert [item.document_type for item in missing] == ["nic"]
    assert len(missing_documents(required, [])) == 2


# Pending and answered fields

def test_unanswered_fields_skip_given_values_and_keep_order():

    mapping = FieldMapping(missing_input=[field("email"), field("phone"), field("address")])

    unanswered = unanswered_fields(mapping, {"phone": "0771234567"})

    assert names_of(unanswered) == ["email", "address"]


def test_pending_form_fields_follow_form_order():

    mapping = FieldMapping(missing_input=[field("email"), field("phone"), field("address")])

    pending = pending_form_fields(mapping, ["address", "email", "unknown_name"])

    assert names_of(pending) == ["email", "address"]


# draft_values

def test_draft_values_mark_typed_values_as_citizen_input():

    mapping = map_form(make_form(), make_profile())

    values = draft_values(mapping, {"email": "a.citizen@example.test"})

    assert values["full_name"].source == "profile"
    assert values["email"].source == "citizen_input"
    assert values["email"].value == "a.citizen@example.test"


def test_typed_value_overrides_a_filled_one():

    mapping = map_form(make_form(), make_profile())

    values = draft_values(mapping, {"full_name": "Other Name"})

    assert values["full_name"].value == "Other Name"
    assert values["full_name"].source == "citizen_input"


# saved_input

def test_draft_of_another_form_gives_nothing():

    form = make_form()
    mapping = map_form(form, make_profile())
    draft = make_draft({"email": ("a.citizen@example.test", "citizen_input")}, form_id="other_form")

    assert saved_input(draft, form, mapping, check_value) == {}


def test_saved_citizen_input_is_returned():

    form = make_form()
    mapping = map_form(form, make_profile())
    draft = make_draft({"email": ("a.citizen@example.test", "citizen_input")})

    assert saved_input(draft, form, mapping, check_value) == {"email": "a.citizen@example.test"}


def test_saved_profile_source_value_is_skipped():

    form = make_form()
    mapping = map_form(form, make_profile())
    draft = make_draft({"email": ("a.citizen@example.test", "profile")})

    assert saved_input(draft, form, mapping, check_value) == {}


def test_invalid_saved_email_is_dropped():

    form = make_form()
    mapping = map_form(form, make_profile())
    draft = make_draft({"email": ("not-an-email", "citizen_input")})

    assert saved_input(draft, form, mapping, check_value) == {}
    assert draft.form_id == FORM_ID
