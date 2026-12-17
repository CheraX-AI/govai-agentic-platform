"""Validate an extractive answer against the actual retrieved evidence."""

import hashlib
import json
import re
from datetime import date

from govai_privacy import mask_text
from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from app.agents.knowledge_agent.schemas import (
    AnswerSource,
    EvidenceReference,
    KnowledgeSource,
)
from app.agents.orchestrator.constants import INSUFFICIENT_KNOWLEDGE_REPLY
from app.llm.exceptions import UnsafeOutputError
from app.llm.safety import checked_output

# This conservative first contract permits whole retrieved passages, not free
# paraphrases. Citation presence alone is not evidence that a claim is true.
# No extra LLM call is made; semantic paraphrase validation remains separate.

GROUNDING_POLICY = """
answer_contract: |
  For a government-service answer, return JSON only with these exact fields:
  {"claims": [{"text": "complete passage copied exactly", "source_ids": ["chunk ID"]}]}
  Each text must copy one complete retrieved passage, including its conditions
  and qualifications, and source_ids must name only its actual chunk ID.
  Do not invent metadata, source IDs, actions or URLs. Do not paraphrase claims.
  Select only passages that answer the citizen's question. If evidence is
  insufficient or conflicting, return {"claims": []}. No prose outside JSON.
"""
MAX_ANSWER_BYTES = 32768
DESTINATION = re.compile(r"https?://|mailto:|tel:|www\.|\[[^\]]+\]\(", re.IGNORECASE)
CITATION_MARKER = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
FEE_VALUE = re.compile(r"\b(?:LKR|Rs\.?)\s*([0-9][0-9,.]*)", re.IGNORECASE)


class GroundedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: StrictStr = Field(min_length=1, max_length=12000)
    source_ids: list[StrictStr] = Field(min_length=1, max_length=1)


class AnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    claims: list[GroundedClaim] = Field(max_length=8)


class GroundedAnswer(BaseModel):
    answer: str
    sources: list[AnswerSource] = Field(default_factory=list)
    provenance: list[EvidenceReference] = Field(default_factory=list)


# Public functions


def validate_grounded_answer(raw, sources, today=None):
    """Resolve references server-side or return a fixed, source-free fallback."""

    today = today or date.today()
    try:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_ANSWER_BYTES:
            raise ValueError("Invalid draft")
        draft = AnswerDraft.model_validate(
            json.loads(raw, object_pairs_hook=unique_fields)
        )
        if not draft.claims:
            return GroundedAnswer(answer=INSUFFICIENT_KNOWLEDGE_REPLY)

        evidence = {}
        for value in sources:
            source = KnowledgeSource.model_validate(value)
            if source.chunk_id in evidence:
                raise ValueError("Ambiguous source")
            evidence[source.chunk_id] = source

        references = []
        provenance = []
        blocks = []
        seen = set()
        fees = None
        undated = False
        for claim in draft.claims:
            source_id = claim.source_ids[0]
            source = evidence.get(source_id)
            if source is None or source_id in seen:
                raise ValueError("Unresolved source")
            if (
                source.publication_status != "published"
                or not source.document_id
                or not source.document_title
                or source.page_number is None
                or not 1 <= source.page_number <= 100000
                or source.verification_status != "reviewed"
            ):
                raise ValueError("Unusable evidence")

            # A whole-passage match retains nearby negation and conditions.
            # A substring match could accept 'eligible' from 'not eligible'.

            if normalize_passage(claim.text) != normalize_passage(source.text):
                raise ValueError("Unsupported claim")
            current_fees = set(FEE_VALUE.findall(claim.text))
            if current_fees:
                if fees is not None and fees != current_fees:
                    raise ValueError("Conflicting fee evidence")
                fees = current_fees
            if source.valid_until and date.fromisoformat(source.valid_until) < today:
                raise ValueError("Expired evidence")
            if source.document_date:
                if date.fromisoformat(source.document_date) > today:
                    raise ValueError("Future-dated evidence")
            else:
                undated = True

            # GA-289's independently verified destination resolver is pending.
            # A copied URL is still not an authorized interactive destination.

            text = checked_output(claim.text.strip())
            title = checked_output(mask_text(source.document_title))
            if (
                DESTINATION.search(text)
                or DESTINATION.search(title)
                or CITATION_MARKER.search(text)
                or CITATION_MARKER.search(title)
            ):
                raise ValueError("Unverified destination")
            number = len(references) + 1
            references.append(
                AnswerSource(number=number, title=title, page=source.page_number)
            )
            provenance.append(
                EvidenceReference(
                    number=number,
                    title=title,
                    page=source.page_number,
                    source_id=source.chunk_id,
                    document_id=source.document_id,
                    passage_sha256=hashlib.sha256(
                        source.text.encode("utf-8")
                    ).hexdigest(),
                    document_date=source.document_date,
                    valid_until=source.valid_until,
                )
            )
            blocks.append(f"{text} [{number}]")
            seen.add(source_id)

        answer = "\n\n".join(blocks)
        if undated:
            answer += (
                "\n\nDocument date unavailable; "
                "verify time-sensitive details with the authority."
            )
        return GroundedAnswer(
            answer=checked_output(answer), sources=references, provenance=provenance
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
        ValidationError,
        UnsafeOutputError,
    ):
        # Never expose the rejected draft, source contents or parsing exceptions.

        return GroundedAnswer(answer=INSUFFICIENT_KNOWLEDGE_REPLY)


# Helper functions


def normalize_passage(text):
    return " ".join(text.split())


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate draft field")
        result[key] = value
    return result
