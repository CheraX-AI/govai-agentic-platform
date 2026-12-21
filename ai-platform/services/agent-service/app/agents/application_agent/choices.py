"""Reads short consent, upload-or-type, review and cancel replies with code only, so no model call is needed."""

import re

# Longer messages are answers or new questions, not a short choice
MAX_CHOICE_WORDS = 10
MAX_CANCEL_WORDS = 6

# Phrases are matched on whole words after normalising, so "don't" is written "don t"
YES_PHRASES = (
    "yes", "y", "yeah", "yep", "yup", "ok", "okay", "alright", "all right", "fine", "sure", "allow", "allowed",
    "agree", "i agree", "go ahead", "go for it", "please do", "of course", "you may", "you can",
)
# Idioms that mean yes although they hold a negative word; removed before the negation check
YES_IDIOMS = ("no problem", "no worries", "not a problem", "don t mind", "dont mind", "do not mind", "why not")
# Any of these turns a reply into a refusal, or into an unclear reply when a yes word is also there
NEGATIONS = (
    "no", "n", "nope", "nah", "not", "don t", "dont", "do not", "never", "can t", "cannot", "won t", "will not",
    "deny", "decline", "refuse", "rather not",
)
# Doubt or conditions: the reply is unclear, so the question is asked again
UNCERTAIN = (
    "not sure", "unsure", "don t know", "dont know", "do not know", "dunno", "maybe", "perhaps", "not now",
    "let me think", "wait", "hmm",
)
# A reply starting with one of these, or holding a word of the second list, asks back instead of answering
QUESTION_STARTS = ("are", "is", "do", "does", "can", "could", "will", "would", "why", "what", "how", "who", "where", "when", "which")
QUESTION_WORDS = ("why", "what", "how", "who", "where", "when")
# Extra doubt words for consent only; "I'll upload it later" is still a clear upload choice
CONSENT_UNCERTAIN = ("later", "but", "only", "except", "unless", "if")
UPLOAD_PHRASES = ("upload", "uploaded", "uploading", "photo", "picture", "scan", "attach")
TYPE_PHRASES = ("type", "typing", "manual", "manually", "myself", "enter", "write", "by hand")
# The web app sends this after the citizen confirms a chat upload; keep it equal to app/web UPLOAD_DONE_MESSAGE
UPLOAD_DONE_MESSAGE = "I uploaded and confirmed my document."
CANCEL_PHRASES = ("cancel", "stop", "quit", "abort", "exit", "never mind", "nevermind", "forget it")
# Words that may surround a cancel command, e.g. "please cancel the application"
CANCEL_FILLERS = ("please", "the", "this", "it", "my", "application", "now", "ok", "okay", "just", "i", "want", "to", "let", "lets", "s")
# Review: an edit word wins, so "not correct, change my district" is an edit, never a confirmation
EDIT_PHRASES = ("edit", "change", "update", "modify", "fix", "wrong", "incorrect", "not correct", "mistake", "correct it")
CONFIRM_PHRASES = (
    "confirm", "confirmed", "i confirm", "correct", "all correct", "looks good", "looks fine", "looks correct",
    "approve", "approved", "yes", "ok", "okay", "fine", "all good", "that s right", "right", "submit",
)
# Label words too common to name one field, e.g. "number" in "Mobile number" and "NIC number"
GENERIC_LABEL_WORDS = ("number", "details", "detail", "first", "second", "full", "line", "date", "place", "name", "other")
MIN_LABEL_WORD = 5
# Words around a field name that hold no value, e.g. "please change my district"
EDIT_FILLERS = CANCEL_FILLERS + EDIT_PHRASES + ("a", "an", "of", "for", "is", "be", "should", "need", "would", "like", "can", "you", "me", "new", "your")


# Public functions

def read_consent(message):
    """True only for a clear yes, False for a clear refusal, None for anything unclear; consent opens saved data, so doubt never counts as yes."""

    # A long message is not a yes or no
    text = normalise(message)
    if not text or len(text.split()) > MAX_CHOICE_WORDS:
        return None

    # Doubt or a condition is never consent, e.g. "not sure", "I don't know", "ok but only my NIC"
    if has_phrase(text, UNCERTAIN) or has_phrase(text, CONSENT_UNCERTAIN):
        return None

    # Yes idioms first, so "no problem" or "why not?" is not read as no or as a question
    idiom = has_phrase(text, YES_IDIOMS)
    rest = remove_phrases(text, YES_IDIOMS)

    # A question back is not an answer, with or without "?", e.g. "are you sure" or "sure, why do you need it"
    if is_question(rest):
        return None

    # A question back, e.g. "are you sure?", is not an answer
    if "?" in str(message) and not idiom:
        return None

    yes = idiom or has_phrase(rest, YES_PHRASES)
    negated = has_phrase(rest, NEGATIONS)
    if yes and not negated:
        return True
    if negated and not yes:
        return False

    return None


def read_choice(message):
    """"upload" or "type" for a clear choice; None when unclear, negated or both."""

    text = normalise(message)
    if not text or len(text.split()) > MAX_CHOICE_WORDS:
        return None

    # A negation or doubt makes the choice unclear, e.g. "I can't upload" or "I don't want to type"
    if has_phrase(text, NEGATIONS) or has_phrase(text, UNCERTAIN):
        return None

    upload = has_phrase(text, UPLOAD_PHRASES)
    typed = has_phrase(text, TYPE_PHRASES)
    if upload and not typed:
        return "upload"
    if typed and not upload:
        return "type"

    return None


def is_cancel(message):
    """True when the whole short message is a command to stop the application, e.g. "cancel" or "please stop it"."""

    # Drop filler words; what is left must be exactly one cancel phrase
    text = normalise(message)
    if not text or len(text.split()) > MAX_CANCEL_WORDS:
        return False

    kept = []
    for word in text.split():
        if word not in CANCEL_FILLERS:
            kept.append(word)

    cancel = " ".join(kept) in CANCEL_PHRASES

    return cancel


def read_review(message):
    """"edit" when the citizen wants a change, "confirm" for a short clear confirmation, else None."""

    text = normalise(message)
    if not text:
        return None

    # Any edit word asks for a change, however long the message
    if has_phrase(text, EDIT_PHRASES):
        return "edit"

    # A confirmation is short and has no negation or doubt
    if len(text.split()) > MAX_CHOICE_WORDS or has_phrase(text, NEGATIONS) or has_phrase(text, UNCERTAIN):
        return None

    if has_phrase(text, CONFIRM_PHRASES):
        return "confirm"

    return None


def fields_named(message, fields):
    """The fields whose label the message names, in form order, e.g. "change my district" names District."""

    text = normalise(message)
    named = []
    for field in fields:
        if names_label(text, field.label):
            named.append(field)

    return named


def only_names(message, fields):
    """True when the message holds field names and filler words only, so it carries no new value."""

    # Remove every label word and filler; anything left could be a value
    words = set()
    for field in fields:
        words.update(normalise(field.label).split())

    for word in normalise(message).split():
        if word not in words and word not in EDIT_FILLERS:
            return False

    return True


def is_upload_done(message):
    """True when the message is the web app's notice that a chat upload was confirmed."""

    done = normalise(message) == normalise(UPLOAD_DONE_MESSAGE)

    return done


# Helper functions

def normalise(message):

    # Lowercase words of letters and digits only
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", str(message).lower()).split())

    return text


def has_phrase(text, phrases):

    # Whole-word match, so "no" never matches inside "now"
    padded = f" {text} "
    for phrase in phrases:
        if f" {phrase} " in padded:
            return True

    return False


def remove_phrases(text, phrases):

    # Blank out each whole-word phrase, then collapse the spaces
    padded = f" {text} "
    for phrase in phrases:
        padded = padded.replace(f" {phrase} ", " ")
    cleaned = " ".join(padded.split())

    return cleaned


def names_label(text, label):

    # The whole label, or one of its distinctive words, as a whole word
    key = normalise(label)
    if key and has_phrase(text, (key,)):
        return True

    for word in key.split():
        if len(word) >= MIN_LABEL_WORD and word not in GENERIC_LABEL_WORDS and has_phrase(text, (word,)):
            return True

    return False


def is_question(text):

    # The first word asks, or a question word appears anywhere
    words = text.split()
    if words and words[0] in QUESTION_STARTS:
        return True

    asks = has_phrase(text, QUESTION_WORDS)

    return asks
