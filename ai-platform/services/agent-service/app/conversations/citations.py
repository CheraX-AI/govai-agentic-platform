"""Bounded citation snapshots tied to a saved answer, not live verification."""

import hashlib
import hmac
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.knowledge_agent.schemas import AnswerSource, EvidenceReference
from app.llm.exceptions import UnsafeOutputError
from app.llm.safety import checked_output

# The snapshot is encrypted separately, using conversation/turn/field AAD.
# It stores identifiers and hashes, never full retrieved passages or provider drafts.

MAX_CITATION_BYTES = 16384
SAVED_REFERENCE_LABEL = "Saved reference (not reverified): "


class CitationBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: int = Field(default=1, ge=1, le=1)
    answer_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    validated_at: str = Field(min_length=20, max_length=40)
    references: list[EvidenceReference] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_snapshot(self):
        timestamp = datetime.fromisoformat(self.validated_at)
        if timestamp.tzinfo is None:
            raise ValueError("Citation timestamp must include a timezone")
        numbers = [reference.number for reference in self.references]
        identities = [reference.source_id for reference in self.references]
        if numbers != list(range(1, len(numbers) + 1)) or len(set(identities)) != len(identities):
            raise ValueError("Invalid citation identities")
        if len(self.model_dump_json().encode("utf-8")) > MAX_CITATION_BYTES:
            raise ValueError("Citation snapshot exceeds the limit")
        return self


# Public functions


def answer_digest(answer):
    return hashlib.sha256(answer.encode("utf-8")).hexdigest()


def make_citation_bundle(answer, references):
    """Create a snapshot only from already validated private provenance."""

    if not references:
        return None
    return CitationBundle(
        answer_sha256=answer_digest(answer),
        validated_at=datetime.now(UTC).isoformat(),
        references=[EvidenceReference.model_validate(value) for value in references],
    )


def check_citation_bundle(answer, bundle):
    """Refuse a snapshot copied to different answer text before it can be saved."""

    if bundle is None:
        return None
    bundle = CitationBundle.model_validate(bundle)
    if not hmac.compare_digest(bundle.answer_sha256, answer_digest(answer)):
        raise ValueError("Citation snapshot does not match the answer")
    return bundle


def saved_sources(answer, bundle):
    """Return historical references, explicitly labelled as not reverified."""

    try:
        bundle = check_citation_bundle(answer, bundle)
        if bundle is None:
            return None
        return [
            AnswerSource(
                number=reference.number,
                title=historical_title(reference.title),
                page=reference.page,
            )
            for reference in bundle.references
        ]
    except (ValueError, TypeError, UnicodeError, UnsafeOutputError):

        # Corrupt or mismatched metadata must not invent a citation or hide the answer.

        return None


def historical_title(title):

    # Truncate on a UTF-8 boundary so the historical label still fits the Go API.

    labelled = SAVED_REFERENCE_LABEL + checked_output(title)
    return labelled.encode("utf-8")[:500].decode("utf-8", errors="ignore")
