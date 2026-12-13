"""Deterministic normalizers that turn raw OCR text into the profile's value formats."""

import re
import unicodedata
from datetime import date

from app.agents.extraction_agent.nic import nic_birth_parts, normalize_nic
from app.agents.extraction_agent.schemas import AddressLines

MAX_NAME_LENGTH = 150
MAX_PLACE_LENGTH = 100
MAX_ADDRESS_LINE_LENGTH = 150
MAX_CODE_LENGTH = 40
MAX_DATE_TEXT_LENGTH = 40
MAX_GENDER_LENGTH = 20
MIN_YEAR = 1900
HIGH_CONFIDENCE = 0.9
MEDIUM_CONFIDENCE = 0.6
LEADING_TRIM = " :;,.-"
TRAILING_TRIM = " :;,-"
TITLE_BREAKS = " .-'/("
NAME_EXTRA = " .'-"
PLACE_EXTRA = " .,'-/()"
ADDRESS_EXTRA = " .'-/()#"
ASCII_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
ASCII_DIGITS = "0123456789"
MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
          "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9,
          "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
          "dec": 12, "december": 12}
HOUSE_NUMBER_PATTERN = re.compile(r"^(no\.?\s*)?\d+[a-z]?(/\d+[a-z]?)?$", re.IGNORECASE | re.ASCII)

# Date shapes tried in order; the order of the groups is given by each shape's kind
DATE_SHAPES = (
    (re.compile(r"(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})", re.ASCII), "ymd"),
    (re.compile(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})", re.ASCII), "dmy"),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?[ ./-]+([a-z]+)[ ,./-]+(\d{4})", re.ASCII), "d_name_y"),
    (re.compile(r"([a-z]+)[ ./-]+(\d{1,2})(?:st|nd|rd|th)?,?[ ]+(\d{4})", re.ASCII), "name_d_y"),
    (re.compile(r"(\d{4})[ ./-]+([a-z]+)[ ./-]+(\d{1,2})", re.ASCII), "y_name_d"),
)


# Public functions

def clean_text(text, max_length):
    """Tidy OCR text; None when it is not text, empty or too long."""

    # Only text can be cleaned
    if not isinstance(text, str):
        return None

    # Fold the characters and turn control characters into spaces
    folded = unicodedata.normalize("NFKC", text)
    chars = []
    for char in folded:
        if unicodedata.category(char).startswith("C"):
            chars.append(" ")
        else:
            chars.append(char)

    # Collapse whitespace and trim stray punctuation; a trailing dot stays for initials
    collapsed = " ".join("".join(chars).split())
    cleaned = collapsed.lstrip(LEADING_TRIM).rstrip(TRAILING_TRIM)

    # Empty or overlong text is unusable
    if not cleaned or len(cleaned) > max_length:
        return None

    return cleaned


def title_case(text):
    """Capitalise each word start; every other letter is lower-cased."""

    # Upper-case a letter at the start or after a break character
    chars = []
    previous = ""
    for char in text:
        if char.isalpha():
            if previous == "" or previous in TITLE_BREAKS:
                chars.append(char.upper())
            else:
                chars.append(char.lower())
        else:
            chars.append(char)
        previous = char

    result = "".join(chars)

    return result


def normalize_name(text):
    """A person's name in the profile format, or None for a wrong read."""

    # Clean the text first
    cleaned = clean_text(text, MAX_NAME_LENGTH)
    if cleaned is None:
        return None

    # Digits and symbols mean a wrong read
    if not only_allowed(cleaned, NAME_EXTRA, digits=False) or count_letters(cleaned) < 2:
        return None

    name = apply_case(cleaned)

    return name


def normalize_place(text):
    """A place name in the profile format, or None."""

    # Clean the text first
    cleaned = clean_text(text, MAX_PLACE_LENGTH)
    if cleaned is None:
        return None

    if not only_allowed(cleaned, PLACE_EXTRA, digits=True) or count_letters(cleaned) < 2:
        return None

    place = apply_case(cleaned)

    return place


def normalize_gender(text):
    """Return male or female, the only values auth-service accepts; else None."""

    # Clean the text first
    cleaned = clean_text(text, MAX_GENDER_LENGTH)
    if cleaned is None:
        return None

    lowered = cleaned.lower()
    if lowered in ("m", "male"):
        return "male"

    if lowered in ("f", "female"):
        return "female"

    return None


def parse_date(text, today):
    """An ISO date (YYYY-MM-DD) from a printed date, day before month; None when unusable."""

    # Clean the text first
    cleaned = clean_text(text, MAX_DATE_TEXT_LENGTH)
    if cleaned is None:
        return None

    # Try each date shape in order
    lowered = cleaned.lower()
    for pattern, kind in DATE_SHAPES:
        found = pattern.fullmatch(lowered)
        if found is None:
            continue

        parts = date_parts(kind, found.groups())
        if parts is None:
            return None

        # Build the date; impossible, too old or future dates are rejected
        try:
            parsed = date(parts[0], parts[1], parts[2])

        except ValueError:
            return None

        if parsed.year < MIN_YEAR or parsed > today:
            return None

        iso = parsed.isoformat()
        return iso

    return None


def normalize_code(text):
    """A certificate number in upper case without spaces; None unless it has a digit."""

    # Clean the text first
    cleaned = clean_text(text, MAX_CODE_LENGTH)
    if cleaned is None:
        return None

    code = cleaned.upper().replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9/-]+", code) or not re.search(r"[0-9]", code):
        return None

    return code


def split_address(text):
    """Split a printed address into the two profile lines; None when unusable."""

    if not isinstance(text, str):
        return None

    # Split on line breaks and commas
    parts = []
    for piece in text.replace("\n", ",").split(","):
        cleaned = clean_text(piece, MAX_ADDRESS_LINE_LENGTH)
        if cleaned is None:
            continue

        # Any other character means a wrong read
        if not only_allowed(cleaned, ADDRESS_EXTRA, digits=True):
            return None

        parts.append(apply_case(cleaned))

    if not parts:
        return None

    # Keep a house number with the street
    if len(parts) >= 2 and HOUSE_NUMBER_PATTERN.match(parts[0]):
        line_1 = parts[0] + ", " + parts[1]
        rest = parts[2:]
    else:
        line_1 = parts[0]
        rest = parts[1:]

    line_2 = ", ".join(rest) if rest else None
    if len(line_1) > MAX_ADDRESS_LINE_LENGTH or (line_2 is not None and len(line_2) > MAX_ADDRESS_LINE_LENGTH):
        return None

    address = AddressLines(line_1=line_1, line_2=line_2)

    return address


def to_confidence(score):
    """Band an OCR score into "high", "medium" or "low"; no score is "medium"."""

    # No score means a middle band
    if score is None:
        return "medium"

    if score >= HIGH_CONFIDENCE:
        return "high"

    if score >= MEDIUM_CONFIDENCE:
        return "medium"

    return "low"


def normalize_value(kind, text, today):
    """Normalize raw text by field kind; addresses use split_address."""

    if kind == "nic":
        # An impossible day code is a misread, not a NIC
        nic = normalize_nic(text)
        value = nic.number if nic is not None and nic_birth_parts(nic.number) is not None else None
        return value

    if kind == "name":
        value = normalize_name(text)
        return value

    if kind == "date":
        value = parse_date(text, today)
        return value

    if kind == "gender":
        value = normalize_gender(text)
        return value

    if kind == "place":
        value = normalize_place(text)
        return value

    if kind == "code":
        value = normalize_code(text)
        return value

    # An address or unknown kind is a programming error, not bad data
    if kind == "address":
        raise ValueError("Use split_address for addresses")

    raise ValueError("Unknown field kind")


# Helper functions

def count_letters(text):

    # Count ASCII letters only
    total = 0
    for char in text:
        if char in ASCII_LETTERS:
            total += 1

    return total


def only_allowed(text, extra, digits):

    # Every character must be an ASCII letter, an allowed symbol, or a digit when digits are allowed
    allowed = ASCII_LETTERS + extra + (ASCII_DIGITS if digits else "")
    for char in text:
        if char not in allowed:
            return False

    return True


def apply_case(text):

    # Capitals or all-lowercase text is title-cased; mixed case is kept as printed
    if text.isupper() or text.islower():
        return title_case(text)

    return text


def date_parts(kind, groups):

    # Return (year, month, day) for a shape, or None for an unknown month name
    if kind == "ymd":
        parts = (int(groups[0]), int(groups[1]), int(groups[2]))
        return parts

    if kind == "dmy":
        parts = (int(groups[2]), int(groups[1]), int(groups[0]))
        return parts

    if kind == "d_name_y":
        month = MONTHS.get(groups[1])
        parts = (int(groups[2]), month, int(groups[0])) if month else None
        return parts

    if kind == "name_d_y":
        month = MONTHS.get(groups[0])
        parts = (int(groups[2]), month, int(groups[1])) if month else None
        return parts

    month = MONTHS.get(groups[1])
    parts = (int(groups[0]), month, int(groups[2])) if month else None

    return parts
