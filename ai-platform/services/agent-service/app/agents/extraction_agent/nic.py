"""Sri Lankan NIC number format and the birth date and gender it encodes, for cross-checks only."""

import re
import unicodedata
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.extraction_agent.schemas import NicFormat

# 2000 is a leap year, so day code 60 is February 29 as the NIC reserves it
LEAP_YEAR = 2000
FEMALE_OFFSET = 500


# Models

class NicNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str = Field(repr=False)
    format: NicFormat


class NicBirthParts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    year_text: str = Field(repr=False)
    month: int = Field(repr=False)
    day: int = Field(repr=False)
    gender: Literal["male", "female"] = Field(repr=False)


# Public functions

def normalize_nic(text):
    """The NIC as NicNumber after removing spaces and hyphens and upper-casing V/X; None when the format is wrong."""

    # Only text can be a NIC
    if not isinstance(text, str):
        return None

    # Fold full-width characters to ASCII, remove separators and upper-case; a wrong read is never repaired
    folded = unicodedata.normalize("NFKC", text)
    value = folded.replace(" ", "").replace("-", "").upper()

    # New format: 12 ASCII digits
    if re.fullmatch(r"[0-9]{12}", value):
        nic = NicNumber(number=value, format="new")
        return nic

    # Old format: 9 digits and V or X
    if re.fullmatch(r"[0-9]{9}[VX]", value):
        nic = NicNumber(number=value, format="old")
        return nic

    return None


def nic_birth_parts(number):
    """The year digits, month, day and gender a valid NIC encodes; None when the day code is impossible."""

    # The number must be a valid NIC
    nic = normalize_nic(number)
    if nic is None:
        return None

    # Split the year digits and the day code by format
    if nic.format == "new":
        year_text = nic.number[0:4]
        day_code = int(nic.number[4:7])
    else:
        year_text = nic.number[0:2]
        day_code = int(nic.number[2:5])

    # Day codes 1-366 are male, 501-866 are female
    if 1 <= day_code <= 366:
        gender = "male"
        day_of_year = day_code
    elif 501 <= day_code <= 866:
        gender = "female"
        day_of_year = day_code - FEMALE_OFFSET
    else:
        return None

    # Turn the day of the year into a month and day
    birthday = date(LEAP_YEAR, 1, 1) + timedelta(days=day_of_year - 1)
    parts = NicBirthParts(year_text=year_text, month=birthday.month, day=birthday.day, gender=gender)

    return parts


def nic_matches_birth_date(number, iso_date):
    """True when an ISO date agrees with the NIC's year (all 4 or the last 2 digits), month and day."""

    parts = nic_birth_parts(number)
    if parts is None:
        return False

    try:
        # Read the date to compare
        birth_date = date.fromisoformat(iso_date)

    except (ValueError, TypeError):
        return False

    # Compare the year by the digits the format holds
    if len(parts.year_text) == 4:
        year_matches = int(parts.year_text) == birth_date.year
    else:
        year_matches = int(parts.year_text) == birth_date.year % 100

    matches = year_matches and parts.month == birth_date.month and parts.day == birth_date.day

    return matches


def nic_matches_gender(number, gender):
    """True when "male" or "female" agrees with the NIC's day code."""

    parts = nic_birth_parts(number)
    if parts is None:
        return False

    matches = parts.gender == gender

    return matches
