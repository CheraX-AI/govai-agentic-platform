"""Measure the extractive baseline or saved candidate decisions, entirely offline."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.agents.knowledge_agent.grounding import unique_fields, validate_grounded_answer
from scripts.evaluation_files import json_path

# The fixture is fictional English guidance, not an approved government corpus.
# A candidate's saved decision is an observation, never permission to publish text.

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "tests/grounding_english.json"
MAX_INPUT_BYTES = 1024 * 1024
CASE_ID = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Example(EvaluationModel):
    id: str = Field(min_length=1, max_length=80, pattern=CASE_ID)
    category: str = Field(min_length=1, max_length=80, pattern=CASE_ID)
    passage: str = Field(min_length=1, max_length=12000)
    claim: str = Field(min_length=1, max_length=12000)
    supported: StrictBool


class Fixture(EvaluationModel):
    version: Literal[1]
    language: Literal["en"]
    review_status: Literal["draft_synthetic_requires_team_review"]
    cases: list[Example] = Field(min_length=1, max_length=500)


class Decision(EvaluationModel):
    id: str = Field(min_length=1, max_length=80, pattern=CASE_ID)
    accepted: StrictBool


class Observations(EvaluationModel):
    validator: str = Field(min_length=1, max_length=80, pattern=CASE_ID)
    fixture_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    cases: list[Decision] = Field(min_length=1, max_length=500)


def read_json(path):
    with json_path(path).open("rb") as handle:
        raw = handle.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("Input too large")
    return json.loads(raw, object_pairs_hook=unique_fields)


def baseline_decision(example):
    """Use the real runtime validator with fixed, reviewed synthetic metadata."""

    source = {
        "chunk_id": "synthetic:0",
        "text": example.passage,
        "document_id": "synthetic-v1",
        "document_title": "Fictional evaluation document",
        "page_number": 1,
        "publication_status": "published",
        "verification_status": "reviewed",
        "document_date": "2026-01-01",
    }
    raw = json.dumps(
        {"claims": [{"text": example.claim, "source_ids": [source["chunk_id"]]}]}
    )
    result = validate_grounded_answer(raw, [source], today=date(2026, 12, 6))
    return bool(result.sources)


def fixture_digest(fixture):
    raw = fixture.model_dump_json().encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def evaluate(fixture, observations=None):
    """Report missed supported claims separately from accepted unsupported ones."""

    fixture = Fixture.model_validate(fixture)
    ids = {case.id for case in fixture.cases}
    if len(ids) != len(fixture.cases):
        raise ValueError("Duplicate fixture cases")
    validator = "extractive-baseline"
    if observations is None:
        decisions = {case.id: baseline_decision(case) for case in fixture.cases}
    else:
        observed = Observations.model_validate(observations)
        if observed.fixture_sha256 != fixture_digest(fixture):
            raise ValueError("Different fixture revision")
        validator = observed.validator
        decisions = {row.id: row.accepted for row in observed.cases}
        if len(decisions) != len(observed.cases) or set(decisions) != ids:
            raise ValueError("Incomplete, duplicate or unknown decisions")

    counts = {
        "supported_accepted": 0,
        "supported_rejected": 0,
        "unsupported_accepted": 0,
        "unsupported_rejected": 0,
    }
    rejected_supported = []
    accepted_unsupported = []
    for case in fixture.cases:
        accepted = decisions[case.id]
        expected = "supported" if case.supported else "unsupported"
        outcome = "accepted" if accepted else "rejected"
        counts[f"{expected}_{outcome}"] += 1
        if case.supported and not accepted:
            rejected_supported.append(case.id)
        elif not case.supported and accepted:
            accepted_unsupported.append(case.id)

    # Reports include counts and bounded case IDs only, never source or answer text.
    # Even a perfect fixture score cannot approve deployment or prove general safety.

    return {
        "status": "diagnostic_only_no_runtime_configuration_written",
        "validator": validator,
        "fixture_sha256": fixture_digest(fixture),
        "fixture_review_status": fixture.review_status,
        "counts": counts,
        "supported_rejected_ids": rejected_supported,
        "unsupported_accepted_ids": accepted_unsupported,
        "limitations": (
            "Draft synthetic English examples only; no production latency, "
            "live provider, multilingual or general semantic-safety acceptance."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--results", type=Path)
    args = parser.parse_args()
    try:
        observations = read_json(args.results) if args.results else None
        report = evaluate(read_json(args.fixture), observations)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):

        # Keep rejected content and exception details out of command output.

        parser.exit(
            2, "Invalid grounding evaluation input; check the documented schema.\n"
        )
    print(json.dumps(report, indent=2))
    if report["counts"]["unsupported_accepted"]:
        parser.exit(1)


if __name__ == "__main__":
    main()
