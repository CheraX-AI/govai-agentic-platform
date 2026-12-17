"""Synthetic critical-fact checks; matching facts do not certify meaning."""

import pytest

from app.agents.knowledge_agent.grounding_facts import preserves_critical_facts


@pytest.mark.parametrize(
    "source, claim",
    [
        ("Applicants must be at least 18 years old.", "You must be 18 or older."),
        ("Applicants must be older than 21.", "Applicants must be over 21."),
        (
            "Only applicants under 16 pay no fee.",
            "Only applicants younger than 16 pay no fee.",
        ),
        ("The fee is LKR 1,250.", "LKR 1250 is the fee."),
        ("The rebate is 10 percent.", "The rebate is 10%."),
        ("Due on 30 April 2027.", "Due on April 30, 2027."),
        ("Due on 2027-04-30.", "Due on 30th April 2027."),
        ("It takes within 5 working days.", "It takes no more than 5 business days."),
        ("A fee of LKR 0.10 applies.", "A fee of LKR 0.1 applies."),
        ("Applicants may apply.", "Applicants can apply."),
    ],
)
def test_recognized_equivalent_formats_preserve_the_fact_signature(source, claim):
    assert preserves_critical_facts(source, claim)


@pytest.mark.parametrize(
    "source, claim",
    [
        ("Applicants must be at least 18.", "Applicants must be older than 18."),
        (
            "Only applicants under 16 pay no fee.",
            "Applicants aged 16 or younger pay no fee.",
        ),
        ("The fee is LKR 100.", "The fee is LKR 200."),
        ("The fee is LKR 100.", "The fee is USD 100."),
        ("A permit is valid for 12 months.", "A permit is valid for 12 years."),
        ("It takes 10 working days.", "It takes 10 calendar days."),
        ("It takes 10 working days.", "It takes 10 days."),
        ("A rebate of 10% applies.", "A rebate of 10 applies."),
        ("Due on 15 June 2027.", "Due on 16 June 2027."),
        ("Due on 15 June 2027.", "Due on 15 July 2027."),
        ("Due on 15 June 2027.", "Due on 15 June 2028."),
        ("Due on 2027-04-30.", "Due on 2027-04-29."),
        ("The adjustment is -100.", "The adjustment is 100."),
        ("The fee is LKR 100.", "No fee applies."),
        ("A permit is needed.", "Permit 123 is needed."),
        ("Use synthetic permit TP-1.", "Use synthetic permit TP-2."),
        ("The amount is 0.12.", "The amount is 0.21."),
        ("The amount is 1.2.", "The amount is 12."),
    ],
)
def test_changed_critical_facts_are_rejected(source, claim):
    assert not preserves_critical_facts(source, claim)


@pytest.mark.parametrize(
    "source",
    [
        "The fee is one hundred rupees.",
        "Due on 01/02/2027.",
        "Due by May 2027.",
        "Due on 31 April 2027.",
        "The fee is 12,34.",
        "The fee is 1.2.3.",
        "The fee is ١٠٠.",
        "The fee is ½.",
        "Applicants must be between 18 and 60.",
        "Applicants must be 18-60.",
        "Applicants must be 18 to 60.",
        "The fee is " + "1" * 33 + ".",
    ],
)
def test_unsupported_or_ambiguous_formats_abstain_even_when_identical(source):
    assert not preserves_critical_facts(source, source)


@pytest.mark.parametrize("value", [None, 100, "", " ", "x" * 12001])
def test_invalid_or_oversized_input_is_not_accepted(value):
    assert not preserves_critical_facts(value, "A synthetic passage.")
    assert not preserves_critical_facts("A synthetic passage.", value)


def test_no_false_mathematical_comparison_inside_an_ordinary_word():
    assert preserves_critical_facts("Recover 100 credits.", "Receive 100 credits.")


def test_equal_signatures_do_not_claim_to_validate_roles_or_non_numeric_conditions():

    # This deliberately demonstrates the layer's limits: a semantic checker and
    # further structured-fact validation are still required before any release.

    assert preserves_critical_facts(
        "The fee is LKR 100 and the deposit is LKR 200.",
        "The fee is LKR 200 and the deposit is LKR 100.",
    )
    assert preserves_critical_facts(
        "Approval is not automatic.", "Approval is automatic."
    )
