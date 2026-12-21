"""Fixed Application Agent replies; they name fields by label and never repeat a value, because memory keeps them."""

NO_SUCH_SERVICE_REPLY = (
    "I couldn't find an online application for that service. "
    "Tell me which service you would like to apply for, or ask me about its procedure."
)
WHICH_SERVICE_REPLY = "Which service would you like to apply for? I can prepare applications for: {services}."
WHICH_SERVICE_OPEN_REPLY = "Which service would you like to apply for? Please tell me its name."
CONSENT_REPLY = (
    "I can prepare a draft of your {form} application for you to review. "
    "May I use the details saved in your GovAI profile to fill it? Nothing will be submitted. Please reply yes or no."
)
CONSENT_AGAIN_REPLY = (
    "Please reply yes if I may use the details saved in your GovAI profile for this application, "
    "or no if you prefer to type them yourself."
)
CONSENT_NEEDED_REPLY = (
    "The {form} form needs details from your confirmed documents, so I can only fill it from your saved details. "
    "Please reply yes if I may use them, or cancel to stop."
)
CHOICE_REPLY = (
    "I don't have confirmed details from your {documents} yet. You can upload your {documents} and I'll fill "
    "the form from {pronoun}, or you can type the details here. Please reply upload or type."
)
CHOICE_AGAIN_REPLY = "Please reply upload to fill the form from your document, or type to enter the details here yourself."
UPLOAD_STEPS_REPLY = (
    "Please upload a photo of your {documents} with the attach button next to the message box, or add {pronoun} "
    "in your Wallet and press Execute. Then check and confirm the details GovAI reads, and I'll continue your {form} "
    "application. If you used the Wallet, tell me done when you have confirmed them."
)
UPLOAD_PENDING_REPLY = (
    "I can't see confirmed details from your {documents} yet. Upload {pronoun} with the attach button next to the "
    "message box, or press Execute on {pronoun} in your Wallet, and confirm the details. Then tell me done. "
    "Or reply type to enter the details here yourself."
)
UPLOAD_SAVED_REPLY = (
    "Thank you. Your confirmed document details are saved in your GovAI profile. "
    "Tell me which service you would like to apply for, or ask me a question."
)
CANCELLED_REPLY = "I've stopped this application. Nothing has been submitted."
PROFILE_REVIEW_REPLY = (
    "Some details in your confirmed profile do not meet the requirements of the {form} form. "
    "Please review your profile in GovAI, then ask me again."
)
ASK_FIELDS_REPLY = "To prepare your {form} application, please tell me your {fields}."
RETRY_FIELDS_REPLY = "I couldn't accept your {fields} for the {form} form. Please check and send {pronoun} again."
DRAFT_READY_REPLY = (
    "Your {form} application is filled in. Please check the details below, then confirm it or tell me what to "
    "change. Nothing has been submitted."
)
DRAFT_SAVED_REPLY = (
    "I saved your {form} application draft with the details below. Some optional details are still empty. "
    "Nothing has been submitted."
)
REVIEW_AGAIN_REPLY = (
    "Please confirm your {form} application if the details are correct, or tell me which detail to change."
)
WHICH_DETAIL_REPLY = "Which detail would you like to change? Choose one below, or type its name."
NEW_VALUE_REPLY = "Please tell me your new {fields}."
LOCKED_DETAIL_REPLY = (
    "Your {fields} {verb} from your confirmed documents or profile, so I can't change {pronoun} here. "
    "Update {pronoun} in your Wallet or Profile, then ask me again."
)
CONFIRMED_REPLY = (
    "Thank you. You confirmed your {form} application, and it is saved as reviewed. "
    "Nothing has been submitted to the department."
)

# Shown when a turn fails; a failed turn is not kept, so the application stays at the step of the last answered turn
START_FAILED_REPLY = (
    "I couldn't start your application just now because the online application service is not responding. "
    "Please try again in a few moments."
)
SERVICE_DOWN_REPLY = (
    "I couldn't reach the online application service just now, so this step was not completed. "
    "Your application is still where we left it. Please send your last message again in a moment."
)
SERVICE_REFUSED_REPLY = (
    "The online application service did not accept this step, so it was not completed. "
    "Your application is still where we left it. Please try again, or reply cancel to stop."
)
MODEL_DOWN_REPLY = (
    "I couldn't read your message just now because the assistant is not responding. "
    "Your application is still where we left it. Please send your last message again in a moment."
)

# Choices shown above the message box; each label must be read by choices.py as the matching answer
CONSENT_OPTIONS = ("Yes", "No")
CHOICE_OPTIONS = ("Upload document", "Type the details")
UPLOAD_OPTIONS = ("I have uploaded it", "Type the details")
REVIEW_OPTIONS = ("Confirm application", "Edit a detail", "Cancel application")
MIN_DETAIL_OPTIONS = 2
MAX_DETAIL_OPTIONS = 6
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


def consent_reply(form_title):

    reply = CONSENT_REPLY.format(form=form_title)

    return reply


def consent_needed_reply(form_title):

    reply = CONSENT_NEEDED_REPLY.format(form=form_title)

    return reply


def choice_reply(documents):

    pronoun = "it" if len(documents) == 1 else "them"
    reply = CHOICE_REPLY.format(documents=join_labels(document_names(documents)), pronoun=pronoun)

    return reply


def upload_steps_reply(form_title, documents):

    pronoun = "it" if len(documents) == 1 else "them"
    reply = UPLOAD_STEPS_REPLY.format(form=form_title, documents=join_labels(document_names(documents)), pronoun=pronoun)

    return reply


def upload_pending_reply(documents):

    pronoun = "it" if len(documents) == 1 else "them"
    reply = UPLOAD_PENDING_REPLY.format(documents=join_labels(document_names(documents)), pronoun=pronoun)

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


def review_again_reply(form_title):

    reply = REVIEW_AGAIN_REPLY.format(form=form_title)

    return reply


def new_value_reply(labels):

    reply = NEW_VALUE_REPLY.format(fields=join_labels(labels))

    return reply


def locked_detail_reply(labels):

    one = len(labels) == 1
    reply = LOCKED_DETAIL_REPLY.format(fields=join_labels(labels), verb="comes" if one else "come", pronoun="it" if one else "them")

    return reply


def confirmed_reply(form_title):

    reply = CONFIRMED_REPLY.format(form=form_title)

    return reply


def detail_options(labels):
    """Up to six details the citizen may change, as choices; any other detail can still be typed by name."""

    # One detail is not a choice
    if len(labels) < MIN_DETAIL_OPTIONS:
        return ()

    options = tuple(labels[:MAX_DETAIL_OPTIONS])

    return options


def draft_ready_reply(form_title):

    reply = DRAFT_READY_REPLY.format(form=form_title)

    return reply


def draft_saved_reply(form_title):

    reply = DRAFT_SAVED_REPLY.format(form=form_title)

    return reply


# Helper functions

def document_names(documents):

    # The department's title, or the document type in words when it sent none
    names = []
    for document in documents:
        names.append(document.title or document.document_type.replace("_", " "))

    return names


def join_labels(labels):

    # "a", "a and b" or "a, b and c"
    if len(labels) <= 1:
        text = "".join(labels)
        return text

    text = ", ".join(labels[:-1]) + " and " + labels[-1]

    return text
