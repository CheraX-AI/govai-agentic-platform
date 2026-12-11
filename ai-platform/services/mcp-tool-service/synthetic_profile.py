"""Synthetic adapter test harness, NOT an identity verifier or live API client.

Context objects are fabricated by tests. Nothing here verifies JWTs, sessions,
signatures or browser consent. Never use these types to authorize real data.
The default MCP server does not import or register this adapter.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Literal, Protocol

from pydantic import Field

from department import StrictModel


FORM_ID = "demo_tin_registration"
FORM_VERSION = "1.0"
PROFILE_SCOPE = "profile:read"
PROFILE_FIELDS = ("full_name", "nic_number", "date_of_birth", "email")
FieldName = Literal["full_name", "nic_number", "date_of_birth", "email"]


class PrivateAccessError(Exception):
    """Only a fixed safe code is exposed; no identity or value in exception text."""
    CODES = frozenset({"authentication_required", "permission_denied",
                       "invalid_arguments", "profile_unavailable", "feature_not_available"})

    def __init__(self, code: str):
        self.code = code if code in self.CODES else "profile_unavailable"
        super().__init__(self.code)


@dataclass(frozen=True, repr=False)
class SyntheticIdentity:
    issuer: str
    subject: str
    expires_at: datetime
    roles: frozenset[str] = frozenset({"citizen"})
    email_verified: bool = True

    def __post_init__(self):
        object.__setattr__(self, "roles", frozenset(self.roles))

    def __repr__(self):
        return "SyntheticIdentity([REDACTED TEST CONTEXT])"


@dataclass(frozen=True, repr=False)
class SyntheticConsent:
    issuer: str
    subject: str
    form_id: str
    form_version: str
    fields: frozenset[str]
    expires_at: datetime
    scopes: frozenset[str] = frozenset({PROFILE_SCOPE})
    audience: str = "synthetic-profile-adapter"
    revoked: bool = False

    def __post_init__(self):
        object.__setattr__(self, "fields", frozenset(self.fields))
        object.__setattr__(self, "scopes", frozenset(self.scopes))

    def __repr__(self):
        return "SyntheticConsent([REDACTED TEST GRANT])"


@dataclass(frozen=True, repr=False)
class SyntheticContext:
    identity: SyntheticIdentity | None
    consent: SyntheticConsent | None

    def __repr__(self):
        return "SyntheticContext([REDACTED TEST CONTEXT])"


@dataclass(frozen=True, repr=False)
class SyntheticProfileRecord:
    issuer: str
    subject: str
    full_name: str
    nic: str
    date_of_birth: str | None
    email: str | None
    revision: int
    # Deliberately unrelated data, to ensure projections do not expose it.
    mobile_number: str = "SYNTHETIC-MOBILE-DO-NOT-RETURN"
    address: str = "SYNTHETIC-ADDRESS-DO-NOT-RETURN"

    def __repr__(self):
        return "SyntheticProfileRecord([REDACTED TEST DATA])"


class SyntheticProfileStore(Protocol):
    async def read(self, issuer: str, subject: str) -> SyntheticProfileRecord | None: ...


class InMemorySyntheticProfiles:
    """Hard-coded examples only; not a general citizen database or draft store."""
    def __init__(self):
        issuer = "https://identity.example.test/realms/synthetic"
        rows = [
            SyntheticProfileRecord(issuer, "synthetic-account-a", "Synthetic Citizen A",
                                   "SYNTHETIC-NIC-A", "2000-01-01", "citizen-a@example.test", 1),
            SyntheticProfileRecord(issuer, "synthetic-account-b", "Synthetic Citizen B",
                                   "SYNTHETIC-NIC-B", None, "citizen-b@example.test", 2),
        ]
        self._rows = MappingProxyType({(row.issuer, row.subject): row for row in rows})

    async def read(self, issuer: str, subject: str) -> SyntheticProfileRecord | None:
        return self._rows.get((issuer, subject))


class ProjectedField(StrictModel):
    value: str = Field(min_length=1, max_length=254, repr=False)
    source: Literal["synthetic_registered_profile", "synthetic_profile_details", "synthetic_verified_email"]


class SyntheticProfileResult(StrictModel):
    data_source: Literal["synthetic_profile"] = "synthetic_profile"
    synthetic: Literal[True] = True
    official_submission_supported: Literal[False] = False
    form_id: Literal["demo_tin_registration"] = FORM_ID
    form_version: Literal["1.0"] = FORM_VERSION
    profile_revision: int = Field(ge=0)
    fields: dict[FieldName, ProjectedField] = Field(repr=False)
    missing_fields: list[FieldName]
    withheld_fields: list[FieldName]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _live(expiry: datetime, now: datetime) -> bool:
    return expiry.tzinfo is not None and expiry.utcoffset() is not None and expiry > now


class SyntheticProfileAdapter:
    def __init__(self, *, mode: str, store: SyntheticProfileStore | None = None,
                 clock: Callable[[], datetime] = _utc_now):
        if mode != "synthetic-test":
            raise ValueError("Only the explicit synthetic-test harness is supported")
        self._store = store if store is not None else InMemorySyntheticProfiles()
        self._clock = clock

    def _authorize(self, context: SyntheticContext | None, form_id: str) -> tuple[SyntheticIdentity, SyntheticConsent]:
        if not isinstance(context, SyntheticContext) or not isinstance(context.identity, SyntheticIdentity):
            raise PrivateAccessError("authentication_required")
        identity = context.identity
        now = self._clock()
        if (not identity.issuer or not identity.subject or not _live(identity.expires_at, now)
                or not identity.email_verified or "citizen" not in identity.roles):
            raise PrivateAccessError("authentication_required")
        if not isinstance(form_id, str) or form_id != FORM_ID:
            raise PrivateAccessError("invalid_arguments")
        grant = context.consent
        if (not isinstance(grant, SyntheticConsent) or grant.revoked
                or not _live(grant.expires_at, now)
                or (grant.issuer, grant.subject) != (identity.issuer, identity.subject)
                or grant.audience != "synthetic-profile-adapter"
                or PROFILE_SCOPE not in grant.scopes
                or grant.form_id != form_id or grant.form_version != FORM_VERSION
                or not grant.fields or not grant.fields.issubset(PROFILE_FIELDS)):
            raise PrivateAccessError("permission_denied")
        return identity, grant

    async def get_citizen_profile(self, form_id: str, *, context: SyntheticContext | None) -> SyntheticProfileResult:
        # context is supplied by a test harness, never by model-visible tool JSON.
        identity, grant = self._authorize(context, form_id)
        try:
            row = await self._store.read(identity.issuer, identity.subject)
        except Exception:
            raise PrivateAccessError("profile_unavailable") from None
        # Repeat checks after asynchronous store access (expiry/revocation at entry
        # cannot authorize a result returned after the grant has expired).
        self._authorize(context, form_id)
        if row is None or (row.issuer, row.subject) != (identity.issuer, identity.subject):
            raise PrivateAccessError("profile_unavailable")
        projection: Mapping[str, tuple[str | None, str]] = {
            "full_name": (row.full_name, "synthetic_registered_profile"),
            "nic_number": (row.nic, "synthetic_registered_profile"),
            "date_of_birth": (row.date_of_birth, "synthetic_profile_details"),
            "email": (row.email, "synthetic_verified_email"),
        }
        fields = {}
        missing = []
        for name in PROFILE_FIELDS:
            if name not in grant.fields:
                continue
            value, source = projection[name]
            if value is None or value == "":
                missing.append(name)
            else:
                fields[name] = {"value": value, "source": source}
        try:
            return SyntheticProfileResult.model_validate({
                "profile_revision": row.revision, "fields": fields,
                "missing_fields": missing,
                "withheld_fields": [name for name in PROFILE_FIELDS if name not in grant.fields],
            })
        except ValueError:
            raise PrivateAccessError("profile_unavailable") from None


class UnavailableCitizenFeatures:
    """Unregistered placeholders. No data access, fake success, or persistence."""
    async def get_citizen_documents(self, form_id: str, *, context: SyntheticContext | None):
        raise PrivateAccessError("feature_not_available")

    async def save_application_draft(self, request: Mapping[str, object], *, context: SyntheticContext | None):
        raise PrivateAccessError("feature_not_available")

    async def get_application_draft(self, draft_id: str, *, context: SyntheticContext | None):
        raise PrivateAccessError("feature_not_available")
