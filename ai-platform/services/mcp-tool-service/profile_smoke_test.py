"""Synthetic policy smoke check, not a deployed identity or consent verifier."""
import asyncio
from datetime import datetime, timedelta, timezone
import sys

from synthetic_profile import (
    FORM_ID, FORM_VERSION, PrivateAccessError, SyntheticConsent, SyntheticContext,
    SyntheticIdentity, SyntheticProfileAdapter, UnavailableCitizenFeatures,
)


def fabricated_context(account: str) -> SyntheticContext:
    issuer = "https://identity.example.test/realms/synthetic"
    subject = "synthetic-account-" + account
    expires = datetime.now(timezone.utc) + timedelta(minutes=1)
    return SyntheticContext(
        SyntheticIdentity(issuer, subject, expires),
        SyntheticConsent(issuer, subject, FORM_ID, FORM_VERSION,
                         frozenset({"full_name", "email"}), expires),
    )


async def main():
    service = SyntheticProfileAdapter(mode="synthetic-test")
    a, b = fabricated_context("a"), fabricated_context("b")
    results = await asyncio.gather(
        service.get_citizen_profile(FORM_ID, context=a),
        service.get_citizen_profile(FORM_ID, context=b),
    )
    if results[0].fields["full_name"].value == results[1].fields["full_name"].value:
        raise RuntimeError("Synthetic account isolation failed")
    if any(set(result.fields) != {"full_name", "email"} for result in results):
        raise RuntimeError("Synthetic projection failed")
    print("PASS: two synthetic accounts receive separate, consent-limited profile projections")
    for context, expected in [
        (None, "authentication_required"),
        (SyntheticContext(a.identity, b.consent), "permission_denied"),
    ]:
        try:
            await service.get_citizen_profile(FORM_ID, context=context)
        except PrivateAccessError as error:
            if error.code != expected:
                raise RuntimeError("Unexpected synthetic policy outcome") from None
        else:
            raise RuntimeError("Invalid synthetic access succeeded")
    print("PASS: missing identity and cross-account consent rejected")
    placeholders = UnavailableCitizenFeatures()
    for call in (
        lambda: placeholders.get_citizen_documents(FORM_ID, context=a),
        lambda: placeholders.save_application_draft({}, context=a),
        lambda: placeholders.get_application_draft("synthetic-id", context=a),
    ):
        try:
            await call()
        except PrivateAccessError as error:
            if error.code != "feature_not_available":
                raise RuntimeError("Unexpected placeholder outcome") from None
        else:
            raise RuntimeError("Placeholder reported success")
    print("PASS: document/draft placeholders unavailable; no records saved")
    print("PASS: synthetic adapter checks only; real login, consent and backend delegation remain unimplemented")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        print("FAIL: synthetic profile smoke test; run pytest for details", file=sys.stderr)
        sys.exit(1)
