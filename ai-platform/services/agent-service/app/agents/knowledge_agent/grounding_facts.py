"""Conservative English critical-fact checks for the offline grounding experiment."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal

# These checks can reject a changed fact; a matching signature does not prove
# support. The runtime still requires whole passages and does not import this file.

MAX_TEXT_LENGTH = 12000
MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
MONTH = "(?:" + "|".join(MONTHS) + ")"
NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)*", re.ASCII)
VALID_NUMBER = re.compile(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?\Z", re.ASCII)
WORD_NUMBER = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b"
)
DATE_PATTERNS = (
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
    re.compile(
        rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<month>{MONTH})\s+(?P<year>\d{{4}})\b"
    ),
    re.compile(
        rf"\b(?P<month>{MONTH})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})\b"
    ),
)
PREFIX_COMPARISONS = (
    (
        (
            r"(?:at least|not less than|no less than|not under|minimum(?: of)?|"
            r"greater than or equal to|>=|≥)\s*$"
        ),
        "ge",
    ),
    (
        (
            r"(?:at most|not more than|no more than|not over|up to|within|maximum(?: of)?|"
            r"less than or equal to|<=|≤)\s*$"
        ),
        "le",
    ),
    (r"(?:more than|greater than|older than|over|above|>)\s*$", "gt"),
    (r"(?:less than|younger than|under|below|<)\s*$", "lt"),
)
SUFFIX_COMPARISONS = (
    (
        r"^\s*(?:years?(?: old)?\s*)?(?:or (?:older|more|above)|and (?:above|over))\b",
        "ge",
    ),
    (
        r"^\s*(?:years?(?: old)?\s*)?(?:or (?:younger|less|below)|and (?:below|under))\b",
        "le",
    ),
)
UNITS = re.compile(
    r"^\s*(working days?|business days?|calendar days?|days?|weeks?|months?|years?|"
    r"hours?|minutes?|percent|%)(?!\w)"
)
CURRENCY = re.compile(r"(?:\b(lkr|rs\.?|usd|eur|gbp)|([$€£]))\s*$")


def preserves_critical_facts(passage, claim):
    """Reject mismatches or unsupported formats, without asserting entailment."""

    if not isinstance(passage, str) or not isinstance(claim, str):
        return False
    if not passage.strip() or not claim.strip():
        return False
    if max(len(passage), len(claim)) > MAX_TEXT_LENGTH:
        return False
    try:
        source_facts = critical_facts(passage)
        claim_facts = critical_facts(claim)
    except (ValueError, ArithmeticError):
        return False
    return source_facts == claim_facts


def critical_facts(text):
    normalized = " ".join(text.casefold().split())
    if any(char.isnumeric() and char not in "0123456789" for char in normalized):
        raise ValueError("Unsupported numeric script")

    # Written quantities and ambiguous slash dates require another parser.
    # Refuse them instead of silently ignoring a fact we cannot compare.

    if WORD_NUMBER.search(normalized) or re.search(r"\d\s*/\s*\d", normalized):
        raise ValueError("Unsupported fact format")
    dates = Counter()
    remainder = normalized
    for pattern in DATE_PATTERNS:
        matches = list(pattern.finditer(remainder))
        for match in reversed(matches):
            month = match["month"]
            month_number = MONTHS.index(month) + 1 if month in MONTHS else int(month)
            value = date(int(match["year"]), month_number, int(match["day"]))
            dates[value.isoformat()] += 1
            remainder = (
                remainder[: match.start()]
                + " " * len(match[0])
                + remainder[match.end() :]
            )

    # Partial dates are not assigned an invented day or month. In particular,
    # the permission verb 'may' must not be mistaken for the calendar month.

    if re.search(rf"\b(?:in|by|until|during|before|after)\s+{MONTH}\b", remainder):
        raise ValueError("Incomplete date")
    if re.search(r"\d\s*(?:-|to|through)\s*\d|\bbetween\s+\d", remainder):
        raise ValueError("Unsupported range")
    quantities = Counter()
    for match in NUMBER.finditer(remainder):
        raw = match[0]
        if len(raw) > 32 or not VALID_NUMBER.fullmatch(raw):
            raise ValueError("Unsupported number")
        before = remainder[max(0, match.start() - 45) : match.start()]
        after = remainder[match.end() : match.end() + 45]
        comparison = comparison_for(before, after)
        unit = unit_for(after)
        currency_match = CURRENCY.search(before)
        currency = currency_match[0].strip().rstrip(".") if currency_match else ""
        quantities[(Decimal(raw.replace(",", "")), comparison, unit, currency)] += 1
    return dates, quantities


def comparison_for(before, after):
    prefix = [
        value
        for pattern, value in PREFIX_COMPARISONS
        if re.search(r"(?<!\w)" + pattern, before)
    ]
    suffix = [
        value for pattern, value in SUFFIX_COMPARISONS if re.search(pattern, after)
    ]
    if prefix and suffix and prefix[0] != suffix[0]:
        raise ValueError("Ambiguous comparison")
    if prefix:
        return prefix[0]
    if suffix:
        return suffix[0]
    return "eq"


def unit_for(after):
    match = UNITS.search(after)
    if not match:
        return ""
    unit = match[0].strip()
    if re.match(r"^\s*years? old\b", after):
        return ""
    if unit.startswith(("working day", "business day")):
        return "working-day"
    if unit == "%":
        return "percent"
    return unit.removesuffix("s")
