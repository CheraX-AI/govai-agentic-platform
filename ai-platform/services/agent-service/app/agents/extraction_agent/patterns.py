"""Values found by their shape rather than a label: the NIC number, and the birth date and gender it encodes."""

import re
from datetime import date

from app.agents.extraction_agent.nic import nic_birth_parts, normalize_nic

# A NIC number as printed: 12 digits, or 9 digits and V or X, maybe split by spaces or hyphens
NIC_SHAPE = re.compile(r"(?<![0-9A-Za-z])[0-9](?:[ -]?[0-9]){8,11}(?:[ -]?[VvXx])?(?![0-9A-Za-z])")

# Old-format NICs (9 digits and V or X) were issued only to people born in the 1900s;
# everyone born from 2000 gets the 12-digit format
OLD_FORMAT_CENTURY = 1900


# Public functions

def find_nic_number(lines):
    """(NIC number, OcrLine) when exactly one valid NIC number appears in the lines, else None.

    Two different numbers are ambiguous, e.g. a serial number beside the NIC, so neither is taken.
    """

    found = {}
    for line in lines:
        for match in NIC_SHAPE.finditer(line.text):

            # Keep only numbers with a valid format and a possible birth day code
            nic = normalize_nic(match.group())
            if nic is None or nic_birth_parts(nic.number) is None:
                continue

            # The first line a number appears on gives its side and confidence
            if nic.number not in found:
                found[nic.number] = line

    if len(found) != 1:
        return None

    number, line = next(iter(found.items()))
    result = (number, line)

    return result


def nic_birth_values(number, today):
    """{"date_of_birth": ISO date, "gender": "male" or "female"} that a NIC number encodes; {} when unusable."""

    # The number must be valid and its day code possible
    parts = nic_birth_parts(number)
    if parts is None:
        return {}

    # An old-format number holds the last two digits of the year
    year = int(parts.year_text)
    if len(parts.year_text) == 2:
        year += OLD_FORMAT_CENTURY

    try:
        # Day code 60 is February 29, which only a leap year has
        birth_date = date(year, parts.month, parts.day)

    except ValueError:
        return {}

    # A birth date in the future means a misread number
    if birth_date > today:
        return {}

    values = {"date_of_birth": birth_date.isoformat(), "gender": parts.gender}

    return values
