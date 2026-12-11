"""Fixed Application Agent replies; they name fields by label and never repeat a value, because memory keeps them."""

NO_SUCH_SERVICE_REPLY = (
    "I couldn't find an online application for that service. "
    "Tell me which service you would like to apply for, or ask me about its procedure."
)
WHICH_SERVICE_REPLY = "Which service would you like to apply for? I can prepare applications for: {services}."
WHICH_SERVICE_OPEN_REPLY = "Which service would you like to apply for? Please tell me its name."
UPLOAD_DOCUMENTS_REPLY = (
    "Before I can prepare your {form} application, please upload your {documents} "
    "in GovAI and confirm the extracted details. Then ask me again."
)
PROFILE_REVIEW_REPLY = (
    "Some details in your confirmed profile do not meet the requirements of the {form} form. "
    "Please review your profile in GovAI, then ask me again."
)
ASK_FIELDS_REPLY = "To prepare your {form} application, please tell me your {fields}."
RETRY_FIELDS_REPLY = "I couldn't accept your {fields} for the {form} form. Please check and send {pronoun} again."
DRAFT_READY_REPLY = (
    "Your {form} application draft is ready. Please open it from your drafts in GovAI to review it. "
    "Nothing has been submitted."
)
DRAFT_SAVED_REPLY = (
    "I saved your {form} application draft. Please open it from your drafts in GovAI to complete and review it. "
    "Nothing has been submitted."
)
DOCUMENT_LABELS = {"nic": "National Identity Card (NIC)"}
MAX_LISTED_SERVICES = 6


# Public functions

def which_service_reply(services):
    """Ask which service; list the titles when there are few."""

    if len(services) > MAX_LISTED_SERVICES:
        reply = WHICH_SERVICE_OPEN_REPLY
        return reply

    titles = []
    for service in services:
        titles.append(service.title)

    reply = WHICH_SERVICE_REPLY.format(services=join_labels(titles))

    return reply


def upload_documents_reply(form_title, document_types):

    names = []
    for document_type in document_types:
        names.append(DOCUMENT_LABELS.get(document_type, document_type.replace("_", " ")))

    reply = UPLOAD_DOCUMENTS_REPLY.format(form=form_title, documents=join_labels(names))

    return reply


def profile_review_reply(form_title):

    reply = PROFILE_REVIEW_REPLY.format(form=form_title)

    return reply


def ask_fields_reply(form_title, labels):

    reply = ASK_FIELDS_REPLY.format(form=form_title, fields=join_labels(labels))

    return reply


def retry_fields_reply(form_title, labels):

    pronoun = "it" if len(labels) == 1 else "them"
    reply = RETRY_FIELDS_REPLY.format(form=form_title, fields=join_labels(labels), pronoun=pronoun)

    return reply


def draft_ready_reply(form_title):

    reply = DRAFT_READY_REPLY.format(form=form_title)

    return reply


def draft_saved_reply(form_title):

    reply = DRAFT_SAVED_REPLY.format(form=form_title)

    return reply


# Helper functions

def join_labels(labels):

    # "a", "a and b" or "a, b and c"
    if len(labels) <= 1:
        text = "".join(labels)
        return text

    text = ", ".join(labels[:-1]) + " and " + labels[-1]

    return text
