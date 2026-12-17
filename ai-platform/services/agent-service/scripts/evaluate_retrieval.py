"""Compare saved retrieval scores with draft English expectations, entirely offline."""

import argparse
import json
import math
from pathlib import Path

from scripts.evaluation_files import json_path

# This tool never creates embeddings, connects to ChromaDB or calls an LLM.
# Its report is diagnostic; it never writes a runtime cutoff or approves evidence.

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "tests/relevance_english.json"
MAX_INPUT_BYTES = 2 * 1024 * 1024


def read_json(path):
    with json_path(path).open("rb") as handle:
        raw = handle.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("Input too large")
    return json.loads(raw)


def evaluate(fixture, observations, max_distance):
    """Count evidence selection errors without claiming factual-answer validation."""

    if not math.isfinite(max_distance) or not 0 < max_distance <= 2:
        raise ValueError("Invalid distance")
    if observations["metric"] != "cosine_distance":
        raise ValueError("Wrong metric")
    if not observations["embedding_model"] or not observations["collection"]:
        raise ValueError("Missing run identity")
    expected = {case["id"]: case for case in fixture["cases"]}
    rows = observations["cases"]
    if len(rows) != len(expected) or {row["id"] for row in rows} != set(expected):
        raise ValueError("Incomplete or duplicated cases")

    counts = {
        "relevant_pass": 0,
        "false_rejection": 0,
        "false_acceptance": 0,
        "irrelevant_rejected": 0,
        "borderline_review": 0,
    }
    for row in rows:
        case = expected[row["id"]]
        accepted = []
        for result in row["results"]:
            distance = result["distance"]
            if isinstance(distance, bool) or not isinstance(distance, (float, int)):
                raise TypeError("Invalid score")
            if not math.isfinite(distance) or not 0 <= distance <= 2:
                raise ValueError("Invalid score")
            if result.get("publication_status") == "published" and distance <= max_distance:
                accepted.append(result)

        # Borderline questions require human interpretation; never force them
        # into a positive/negative label just to improve the reported numbers.

        if case["kind"] == "borderline":
            counts["borderline_review"] += 1
        elif case["kind"] == "irrelevant":
            counts["false_acceptance" if accepted else "irrelevant_rejected"] += 1
        else:
            correct = any(
                result.get("document_id") == fixture["documents"][passage["document"]]["sha256"]
                and result.get("page_number") == passage["page"]
                for result in accepted
                for passage in case["expected_passages"]
            )
            counts["relevant_pass" if correct else "false_rejection"] += 1
            if accepted and not correct:
                counts["false_acceptance"] += 1

    return {
        "status": "diagnostic_only_no_runtime_configuration_written",
        "fixture_review_status": fixture["review_status"],
        "max_distance": max_distance,
        "counts": counts,
        "limitations": "Selection checks only; review borderline cases and held-out questions.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--max-distance", type=float, required=True)
    args = parser.parse_args()
    try:
        report = evaluate(read_json(args.fixture), read_json(args.results), args.max_distance)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):

        # Do not echo files, questions, returned passage text or exception values.

        parser.exit(2, "Invalid evaluation input; check the documented schema.\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
