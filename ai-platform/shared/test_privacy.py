"""Synthetic shared-policy cases; no citizen data or network access."""

import json
from pathlib import Path

import pytest
from govai_privacy import MaskingError, mask_data, mask_text


def test_versioned_provider_fixtures_are_complete_and_consistent():
    fixture = json.loads(
        Path(__file__).with_name("safety_cases.json").read_text(encoding="utf-8")
    )
    assert fixture["version"] == 1
    assert fixture["classification"] == "synthetic-test-data-only"
    cases = fixture["cases"]
    assert len({case["id"] for case in cases}) == len(cases)
    assert {case["language"] for case in cases} == {"en", "si", "ta", "mixed"}
    for case in cases:
        assert all(value in case["text"] for value in case["originals"])
        cleaned = mask_text(case["text"])
        assert all(value not in cleaned for value in case["originals"])
        assert all(value in cleaned for value in case["placeholders"])
        if not case["originals"]:
            assert cleaned == case["text"]


# Positive fixtures exercise whole values, format variation and script adjacency.
# These synthetic numbers are identifiers only for testing the masking contract.


@pytest.mark.parametrize(
    "value,placeholder",
    [
        ("901234567V", "[NIC]"),
        ("90 123 4567 x", "[NIC]"),
        ("199512345678", "[NIC]"),
        ("1995-123-45678", "[NIC]"),
        ("1 9 9 5 1 2 3 4 5 6 7 8", "[NIC]"),
        ("１９９５１２３４５６７８", "[NIC]"),
        ("௧௯௯௫௧௨௩௪௫௬௭௮", "[NIC]"),
        ("N1234567", "[PASSPORT]"),
        ("n 123-4567", "[PASSPORT]"),
        ("0771234567", "[PHONE]"),
        ("011 234 5678", "[PHONE]"),
        ("077.123.4567", "[PHONE]"),
        ("(077) 1234567", "[PHONE]"),
        ("0771234567x123", "[PHONE]"),
        ("+94 77 123 4567", "[PHONE]"),
        ("0094 77 1234567", "[PHONE]"),
        ("94 77 1234567", "[PHONE]"),
        ("+94 (0)77 1234567", "[PHONE]"),
        ("+44 7700 900123", "[PHONE]"),
        ("synthetic.user+demo@example.test", "[EMAIL]"),
        ("synthetic @ example.test", "[EMAIL]"),
        ("synthetic@example . test", "[EMAIL]"),
        ("சோதனை@example.test", "[EMAIL]"),
        ("ｓｙｎｔｈ＠ｅｘａｍｐｌｅ．ｔｅｓｔ", "[EMAIL]"),
    ],
)
def test_identifier_variants(value, placeholder):
    assert mask_text(value) == placeholder


@pytest.mark.parametrize(
    "text",
    [
        "මගේ NIC 901234567V සහ දුරකථනය 0771234567 අලුත් කරන්නේ කෙසේද?",
        "எனது N1234567 மற்றும் synthetic@example.test மாற்றுவது எப்படி?",
        "mage NIC 199512345678; enathu phone +94 77 1234567 please help",
    ],
)
def test_mixed_language_multiple_identifiers(text):
    cleaned = mask_text(text)
    assert cleaned != text
    for original in (
        "901234567V",
        "0771234567",
        "N1234567",
        "synthetic@example.test",
        "199512345678",
        "+94 77 1234567",
    ):
        assert original not in cleaned
    assert mask_text(cleaned) == cleaned


@pytest.mark.parametrize(
    "text",
    [
        "What are the NIC renewal requirements?",
        "The fee is LKR 5000. The deadline is 2026-12-31.",
        "Use form B123 and reference ABC1234567; office hours are 08:30-16:30.",
        "Payment is 1,234,567.89 and processing takes 14 days.",
        "[NIC] [PASSPORT] [PHONE] [EMAIL]",
        "ජාතික හැඳුනුම්පත අලුත් කරන්නේ කෙසේද?",
        "கடவுச்சீட்டை புதுப்பிப்பது எப்படி?",
    ],
)
def test_benign_guidance_is_unchanged(text):
    assert mask_text(text) == text


def test_overlapping_matches_do_not_split_identifiers():
    assert mask_text("199512345678 0771234567@example.test") == "[NIC] [EMAIL]"


@pytest.mark.parametrize("label", ["Passport number:", "ගමන් බලපත්‍ර:", "கடவுச்சீட்டு:"])
def test_labeled_passports_cover_other_alphanumeric_formats(label):
    assert mask_text(label + " AB1234567") == label + " [PASSPORT]"
    assert mask_text(label + " 123456789") == label + " [PASSPORT]"


def test_passport_word_does_not_mask_ordinary_guidance():
    assert mask_text("Passport renewal requirements") == "Passport renewal requirements"


def test_nested_metadata_is_copied_including_keys_and_numeric_ids():
    original = {"synthetic@example.test": [199512345678, {"q": "N1234567"}]}
    assert mask_data(original) == {"[EMAIL]": ["[NIC]", {"q": "[PASSPORT]"}]}
    assert list(original) == ["synthetic@example.test"]
    assert original["synthetic@example.test"][0] == 199512345678


def test_named_metadata_fields_mask_values_without_assuming_a_known_format():
    original = {
        "passportNumber": "AB123456789",
        "phone_number": 771234567,
        "nic": "123456789",
        "email_enabled": False,
        "fee": 5000,
    }
    assert mask_data(original) == {
        "passportNumber": "[PASSPORT]",
        "phone_number": "[PHONE]",
        "nic": "[NIC]",
        "email_enabled": False,
        "fee": 5000,
    }
    assert original["phone_number"] == 771234567


def test_masked_metadata_keys_cannot_silently_overwrite_each_other():
    with pytest.raises(MaskingError):
        mask_data({"one@example.test": "first", "two@example.test": "second"})


def test_long_passport_label_whitespace_has_bounded_matching_work():
    text = "passport" + " " * 100_000 + "not1identifier"
    assert mask_text(text) == text


@pytest.mark.parametrize(
    "value",
    [object(), {1: "bad key"}, "x" * 1_048_577],
    ids=["unsupported-object", "non-string-key", "oversized-text"],
)
def test_unhandled_inputs_fail_without_echoing(value):
    with pytest.raises(MaskingError, match="Unsupported or oversized"):
        mask_data(value)


def test_deep_payloads_fail_closed():
    value = "synthetic@example.test"
    for _ in range(18):
        value = [value]
    with pytest.raises(MaskingError):
        mask_data(value)


def test_long_non_matching_text_and_punctuation_are_safe():
    text = "a" * 60_000 + " (synthetic@example.test). " + "z" * 60_000
    assert mask_text(text) == "a" * 60_000 + " ([EMAIL]). " + "z" * 60_000
