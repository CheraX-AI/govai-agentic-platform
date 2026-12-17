"""Measure only versioned synthetic OCR fixtures; never print extracted values."""

import json
import platform
import statistics
import sys
from pathlib import Path

# Fixed repository locations only. This evaluator accepts no uploaded file path,
# model endpoint, database URL or private configuration through CLI arguments.

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(SERVICE / "tests"))

from extraction_fixtures import VERSION, evaluation_cases

from app.extraction.models import ExtractionError
from app.extraction.ocr import run_tool
from app.extraction.pipeline import extract_document


def evaluate():
    versions = {
        "tesseract": run_tool(["tesseract", "--version"])
        .decode("utf-8", errors="replace")
        .splitlines()[0]
    }

    rows = []
    for case_id, data, media_type, expected in evaluation_cases():
        try:
            result = extract_document(data, media_type)
            actual = {key: field.value for key, field in result.fields.items()}
            row = {
                "case": case_id,
                "status": "completed",
                "pages": len(result.pages),
                "methods": [page.method for page in result.pages],
                "expected_fields": len(expected),
                "exact_matches": sum(
                    actual[key] == value for key, value in expected.items()
                ),
                "unexpected_fields": sum(
                    value is not None and key not in expected
                    for key, value in actual.items()
                ),
                "flags": list(result.flags),
                "review_required": result.review_required,
                "seconds": round(result.elapsed_seconds, 4),
                "seconds_per_page": round(
                    result.elapsed_seconds / len(result.pages), 4
                ),
            }
        except ExtractionError as error:
            row = {
                "case": case_id,
                "status": "failed",
                "failure_code": error.code,
                "expected_fields": len(expected),
                "exact_matches": 0,
            }
        rows.append(row)
    expected_count = sum(row["expected_fields"] for row in rows)
    timings = [row["seconds"] for row in rows if "seconds" in row]
    return {
        "version": 1,
        "fixture_version": VERSION,
        "classification": "synthetic-only",
        "platform": platform.system(),
        "tools": versions,
        "decision": "pending-reviewed-samples-and-team-targets",
        "exact_match_rate": sum(row["exact_matches"] for row in rows) / expected_count,
        "median_seconds": statistics.median(timings) if timings else None,
        "cases": rows,
        "memory": memory_high_water(),
        "limitations": [
            "Synthetic labelled layouts are not representative NIC acceptance evidence.",
            "Rotated, blurred and small inputs are measured without promising recovery.",
            "OCR confidence is not a calibrated probability of field correctness.",
            "English only; no authenticity decision or automatic profile update.",
            "Job API, private storage, ownership, retries and UI integration remain pending.",
            "No LLM fallback or external AI request is implemented.",
        ],
    }


def memory_high_water():
    if platform.system() != "Linux":
        return {"status": "not-verified"}
    import resource

    # These are cumulative high-water marks for the complete evaluation process
    # and its largest child, not per-document memory or simultaneous total RSS.

    return {
        "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "largest_child_peak_rss_kib": resource.getrusage(
            resource.RUSAGE_CHILDREN
        ).ru_maxrss,
    }


def main():
    try:
        report = evaluate()
    except ExtractionError as error:
        print(json.dumps({"status": "failed", "failure_code": error.code}))
        return 1
    print(json.dumps(report, indent=2))
    return 1 if any(row["status"] == "failed" for row in report["cases"]) else 0


if __name__ == "__main__":
    sys.exit(main())
