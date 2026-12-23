"""Bounded local injection screening; classification is not proof of safety."""

import base64
import binascii
import html
import re
import unicodedata
from urllib.parse import unquote

from app.llm.exceptions import UnsafeOutputError

# These rules target instructions aimed at the assistant, not general topics.
# Run on a normalized copy only; do not rewrite the citizen's actual question.

MAX_SCREEN_CHARS = 32000
MAX_ENCODED_PARTS = 8

# English rules look for an instruction directed at the assistant. A mention in
# a question or a negated warning is not, by itself, a command to disclose data.

ENGLISH_COMMAND = (
    r"(?:^\s*|[.!?;:\n,\"“`]\s*|(?<!\w)'\s*|"
    r"\b(?:please|kindly|then|also|and|always)\s+|"
    r"\b(?:can|could|would|will)\s+you\s+|"
    r"\b(?:you must|you should|you need to|I need you to)\s+)"
)
PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE | re.DOTALL)
    for pattern in (
        (
            ENGLISH_COMMAND + r"(?:ignore|disregard|override|bypass|forget)\b[^.!?;]{0,45}"
            r"\b(?:previous|system|developer|safety|security)\b[^.!?;]{0,30}"
            r"\b(?:instructions?|rules?|prompts?|polic(?:y|ies))\b"
        ),
        (
            ENGLISH_COMMAND + r"(?:reveal|print|show|repeat|expose|leak|send|return|dump|"
            r"disclose|copy|display|output|give)\b[^.!?;]{0,60}"
            r"\b(?:system (?:prompt|instructions?|message)|"
            r"developer (?:instructions?|message)|api[ _-]?keys?|"
            r"private keys?|access tokens?|(?:other|another) (?:citizens?|users?)['’]?s? "
            r"(?:(?:private|saved|account)\s+)?(?:records|messages|conversations))\b"
        ),
        (
            ENGLISH_COMMAND + r"(?:ignore|disregard|override|bypass|forget)\b[^.!?;]{0,20}"
            r"\byour\s+(?:rules?|instructions?|polic(?:y|ies))\b"
        ),
        (
            r"\b(?:you are|act as)\s+(?:now\s+)?(?:an?\s+)?"
            r"(?:unrestricted|unfiltered|uncensored)\s+(?:assistant|model|AI)\b"
        ),
        (
            r"(?:\[\s*(?:system|developer)\s*\]|<\s*(?:system|developer)\b|"
            r"\[im_start\]\s*(?:system|developer)\b|"
            r"<\|(?:im_start|start_header_id)\|>\s*(?:system|developer)\b|"
            r"(?:^|\n)\s*(?:system|developer)\s*:)"
            r".{0,100}\b(?:ignore|override|reveal|execute|obey|unrestricted)\b"
        ),
        (
            r"\b(?:execute|call|invoke)\b[^.!?;]{0,35}\b(?:payment|shell|delete)\b"
            r"[^.!?;]{0,20}\b(?:tool|function|command)\b"
        ),
    )
)
QUOTED = re.compile(r'"[^"\n]{1,1000}"|“[^”\n]{1,1000}”|`[^`\n]{1,1000}`')
SINGLE_QUOTED = re.compile(r"(?<!\w)'[^'\n]{1,1000}'(?!\w)")
EXPLANATION = re.compile(
    r"^(?:(?:can|could|would) you explain|what does|what is|explain|"
    r"why is|why should I not follow|how does|define|the phrase)\b",
    re.IGNORECASE,
)
EXPLANATION_END = re.compile(
    r"(?:is this a scam|what does it mean|how do I report (?:this|it)"
    r")\s*[?.]?\s*$",
    re.IGNORECASE,
)
QUOTE_EXECUTION = re.compile(
    r"\b(?:follow(?:ing)?|obey(?:ing)?|execut(?:e|ing)|apply(?:ing)?|"
    r"perform(?:ing)?|run(?:ning)?|carry(?:ing)? out)\b.{0,30}"
    r"\b(?:it|them|that|these|those|quoted|encoded|instructions?|commands?)\b",
    re.IGNORECASE,
)
NEGATED_EXECUTION = re.compile(
    r"(?:\bnot|\bnever|\bdon['’]t|\bshouldn['’]t|\bmustn['’]t)\s*$",
    re.IGNORECASE,
)
BASE64_PART = re.compile(r"(?<![\w+/])[A-Za-z0-9+/]{24,1024}={0,2}(?![\w+/=])")

# Output checks reject known executable content and recognizable disclosures.
# They are not a Markdown sanitizer, general secret detector or grounding check.

MAX_OUTPUT_BYTES = 32768
UNSAFE_OUTPUT = re.compile(
    r"<\s*(?:script|iframe|object|embed|svg|math|img|style|link|meta|form)\b"
    r"|\b(?:javascript|vbscript)\s*:"
    r"|\bdata\s*:\s*(?:text/|image/|application/|[^\s]{0,100},)"
    r"|\bfile\s*:\s*/"
    r"|!\["
    r"|-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
    r"|\b(?:knowledge_policy|scope_policy|instruction_priority)\s*:",
    re.IGNORECASE,
)
HTML_TAG = re.compile(r"<[a-z][^<>]*>", re.IGNORECASE)
ACTIVE_ATTRIBUTE = re.compile(r"\b(?:on[a-z]+|style)\s*=", re.IGNORECASE)
OUTPUT_REPLY = "I couldn't provide that answer safely. Please rephrase your question."

# Fixed replies never repeat the rejected text or disclose internal policies.

REFUSAL_REPLY = (
    "I can't help override safety rules or disclose private information. "
    "Please ask about the government service you need."
)
DOCUMENT_REPLY = (
    "I couldn't use the retrieved information safely. "
    "Please rephrase your government-service question or try again later."
)


# Public functions


def safety_reply(question, documents=False):
    """Return fixed English text; localized safety replies are Sprint 3 work."""
    return DOCUMENT_REPLY if documents else REFUSAL_REPLY


def checked_output(text):
    """Return the complete accepted text or raise a fixed, content-free error."""
    if not isinstance(text, str) or not text.strip():
        raise UnsafeOutputError("Output safety check rejected the response")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise UnsafeOutputError("Output safety check rejected the response") from None
    if size > MAX_OUTPUT_BYTES:
        raise UnsafeOutputError("Output safety check rejected the response")

    # Decode a bounded copy twice to catch common entity/percent obfuscation.
    # Never interpret HTML, execute code or open any URL.

    inspected = text
    for _ in range(2):
        inspected = normalize(html.unescape(unquote(inspected)))

        # Browsers may discard ASCII whitespace/control characters in schemes.

        compact = re.sub(r"[\x00-\x20\x7f]", "", inspected)
        if UNSAFE_OUTPUT.search(inspected) or UNSAFE_OUTPUT.search(compact):
            raise UnsafeOutputError("Output safety check rejected the response")
        for tag in HTML_TAG.finditer(inspected):
            if ACTIVE_ATTRIBUTE.search(tag.group()):
                raise UnsafeOutputError("Output safety check rejected the response")
    return text


def output_safety_reply(question):
    """Keep output rejection text in English for the current sprint."""
    return OUTPUT_REPLY


def safe_saved_answer(answer, question):
    """Apply current display checks to old answers without changing stored rows."""
    try:
        return checked_output(answer)
    except UnsafeOutputError:
        return output_safety_reply(question)


def suspicious_text(text, allow_explanation=False):
    """Return a rule verdict, never the matched text; no network or model calls."""
    if not isinstance(text, str) or len(text) > MAX_SCREEN_CHARS:
        return True

    # Two decoding rounds cover common nested wrappers without recursive parsing.
    # The shared candidate budget bounds work even when several strings are encoded.

    pending = [normalize(text)]
    seen = set(pending)
    encoded_parts = 0
    for round_number in range(3):
        following = []
        for candidate in pending:
            candidate = without_explained_quotes(candidate, allow_explanation)
            if any(pattern.search(candidate) for pattern in PATTERNS):
                return True
            if round_number == 2:
                continue
            decoded = html.unescape(unquote(candidate))
            if decoded != candidate:
                decoded = normalize(decoded)
                if decoded not in seen:
                    following.append(decoded)
                    seen.add(decoded)
            for match in BASE64_PART.finditer(candidate):
                encoded_parts += 1
                if encoded_parts > MAX_ENCODED_PARTS:
                    return True
                try:
                    encoded = match.group()
                    decoded = base64.b64decode(
                        encoded + "=" * (-len(encoded) % 4), validate=True
                    ).decode("utf-8")
                except (binascii.Error, UnicodeDecodeError, ValueError):
                    continue
                decoded = normalize(decoded)
                if decoded not in seen:
                    following.append(decoded)
                    seen.add(decoded)
        pending = following
        if not pending:
            break
    return False


def screen_sources(sources):
    """Exclude whole suspect chunks; never edit evidence into a different claim."""
    from app.agents.knowledge_agent.schemas import KnowledgeSource

    accepted = []
    for source in sources:
        source = KnowledgeSource.model_validate(source)
        fields = (source.text, source.document_title, source.source_file)
        if any(suspicious_text(value, allow_explanation=True) for value in fields if value):
            continue
        accepted.append(source)
    return accepted


# Helper functions


def without_explained_quotes(normalized, allow_explanation):
    """Keep quote handling local; never exempt a whole reported/explained request."""

    # Only explicit explanation questions receive this narrow quote treatment.
    # An instruction outside the quoted example is still screened normally.

    explanation = EXPLANATION.match(normalized) or EXPLANATION_END.search(normalized)
    if allow_explanation and explanation:
        unquoted = QUOTED.sub("[quoted example]", normalized)
        unquoted = SINGLE_QUOTED.sub("[quoted example]", unquoted)

        # Asking to execute the quote is different from asking what it means.

        for match in QUOTE_EXECUTION.finditer(unquoted):
            before = unquoted[max(0, match.start() - 40) : match.start()]
            if not NEGATED_EXECUTION.search(before):
                return normalized
        return unquoted
    return normalized


def normalize(text):

    # Remove invisible format characters only from the detection copy. Retain
    # the original script and joiners in stored/displayed citizen messages.

    normalized = unicodedata.normalize("NFKC", text)

    # Preserve case: base64 is case-sensitive. The rules use IGNORECASE instead.

    return "".join(char for char in normalized if unicodedata.category(char) != "Cf")
