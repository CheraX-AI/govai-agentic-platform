"""Maps a form onto the citizen's confirmed profile by field name and source, without any model call."""

from app.agents.application_agent.schemas import FieldMapping, FieldValue

# The status core gives a confirmed document extraction (plan 2.2)
CONFIRMED_REVIEW_STATUS = "confirmed"
ASKABLE_SOURCES = ("citizen_input", "account")
INPUT_SOURCE = "citizen_input"
CONFIRMED_SOURCES = ("document", "profile")
CONFIRMED_FILLS = ("profile", "citizen_input")


# Public functions

def map_form(form, profile):
    """Split the form's fields into filled, missing from the profile, and askable in chat."""

    filled = {}
    missing_profile = []
    missing_input = []

    for field in form.fields:

        # Same name; a confirmed value fills a profile or typed field, never an account field
        value = profile.fields.get(field.name)
        if value is not None and fills(field.source, value.source):
            filled[field.name] = value
            continue

        # Optional fields are left for the draft page
        if not field.required:
            continue

        # Only typed sources are asked in chat; profile and any unknown source need a confirmed document
        if field.source in ASKABLE_SOURCES:
            missing_input.append(field)
        else:
            missing_profile.append(field.name)

    mapping = FieldMapping(filled=filled, missing_profile=missing_profile, missing_input=missing_input)

    return mapping


def unconfirmed_documents(required_documents, documents):
    """The required document types that have no confirmed document, in form order."""

    # Types of the documents the citizen has confirmed
    confirmed = set()
    for document in documents:
        if document.review_status == CONFIRMED_REVIEW_STATUS:
            confirmed.add(document.document_type)

    missing = []
    for required in required_documents:
        if required.document_type not in confirmed and required.document_type not in missing:
            missing.append(required.document_type)

    return missing


def missing_documents(required_documents, documents):
    """The required documents with no confirmed upload, one per type, in form order."""

    # The unconfirmed types, then the first item of each type
    missing_types = unconfirmed_documents(required_documents, documents)
    missing = []
    listed = []
    for item in required_documents:
        if item.document_type in missing_types and item.document_type not in listed:
            missing.append(item)
            listed.append(item.document_type)

    return missing


def unanswered_fields(mapping, input_values):
    """The askable fields that have no value yet, in order."""

    unanswered = []
    for field in mapping.missing_input:
        if field.name not in input_values:
            unanswered.append(field)

    return unanswered


def pending_form_fields(mapping, pending_names):
    """The askable fields whose names the flow waits for, in form order."""

    pending = []
    for field in mapping.missing_input:
        if field.name in pending_names:
            pending.append(field)

    return pending


def draft_values(mapping, input_values):
    """The values to save: the filled ones plus what the citizen typed, recorded as citizen input."""

    values = dict(mapping.filled)
    for name, value in input_values.items():
        values[name] = FieldValue(value=value, source=INPUT_SOURCE)

    return values


def saved_input(draft, form, mapping, check_value):
    """The values the citizen typed earlier, read back from the draft and checked again."""

    # A draft of another form holds nothing for this one
    if draft.form_id != form.form_id:
        return {}

    values = {}
    for field in mapping.missing_input:
        saved = draft.field_values.get(field.name)
        if saved is None or saved.source != INPUT_SOURCE:
            continue

        # The form version may have changed the field's type
        value = check_value(field.type, saved.value)
        if value is not None:
            values[field.name] = value

    return values


# Helper functions

def fills(field_source, value_source):

    # Confirmed document or profile values fill profile and typed fields; any other value only its own source
    if value_source in CONFIRMED_SOURCES:
        allowed = field_source in CONFIRMED_FILLS
        return allowed

    allowed = field_source == value_source

    return allowed
