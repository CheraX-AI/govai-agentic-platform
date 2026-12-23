"""Run fixed GA-223 regression groups and publish content-free pass/fail reports."""

import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

# Only checked-in synthetic suites are selectable; no arbitrary paths or pytest
# options enter this runner. Reports never contain assertion values or tracebacks.

PLATFORM = Path(__file__).resolve().parents[3]
SUITES = {
    "agent": {
        "outbound-pii": ["tests/test_pii_boundary.py"],
        "input-injection": ["tests/test_input_safety.py"],
        "output-actions": ["tests/test_output_safety.py"],
        "retrieval-relevance": ["tests/test_relevance.py"],
        "citation-grounding": ["tests/test_grounding.py"],
        "citation-history": ["tests/test_citation_persistence.py"],
        "storage-telemetry": ["tests/test_data_privacy.py"],
        "shared-masking": ["../../shared/test_privacy.py"],
    },
    "knowledge": {
        "outbound-pii": ["tests/unit/test_pii_boundary.py"],
        "retrieval-contract": ["tests/unit/test_retriever.py"],
        "embedding-errors": ["tests/unit/test_embedding_exceptions.py"],
        "shared-masking": ["../../../shared/test_privacy.py"],
    },
    "postgres": {
        "encrypted-postgres": ["tests/test_data_privacy_postgres.py"],
    },
}
SERVICE_PATHS = {
    "agent": PLATFORM / "services/agent-service",
    "knowledge": PLATFORM / "services/knowledge-service/rag",
    "postgres": PLATFORM / "services/agent-service",
}


class DiscardOutput:
    def write(self, text):
        return len(text)

    def flush(self):
        pass


class SafetyResults:
    def __init__(self, groups):
        self.files = {
            Path(path).resolve(): group
            for group, paths in groups.items()
            for path in paths
        }
        self.groups = {
            name: {"collected": 0, "passed": 0, "failed": 0, "skipped": 0}
            for name in groups
        }
        self.failed_ids = set()
        self.test_groups = {}
        self.collection_errors = 0

    def pytest_collection_modifyitems(self, items):
        for item in items:
            group = self.files.get(Path(item.path).resolve())
            if group is None:
                raise ValueError("Unexpected safety test file")
            self.groups[group]["collected"] += 1
            self.test_groups[item.nodeid] = group

    def pytest_collectreport(self, report):
        if report.failed:
            self.collection_errors += 1

    def pytest_runtest_logreport(self, report):
        # Pytest node IDs are relative to its root directory, which can differ
        # from the service directory when shared tests are included.

        group = self.test_groups.get(report.nodeid)
        if group is None:
            self.collection_errors += 1
            return
        if report.failed:
            self.groups[group]["failed"] += 1

            # Hash the complete node ID; parameter IDs can otherwise contain text.

            self.failed_ids.add(hashlib.sha256(report.nodeid.encode()).hexdigest()[:16])
        elif report.skipped:
            self.groups[group]["skipped"] += 1
        elif report.when == "call":
            self.groups[group]["passed"] += 1

    def report(self, suite, exit_code):
        incomplete = [
            name
            for name, counts in self.groups.items()
            if not counts["collected"]
            or counts["passed"] != counts["collected"]
            or counts["failed"]
            or counts["skipped"]
        ]
        passed = exit_code == 0 and not incomplete and self.collection_errors == 0
        return {
            "version": 1,
            "suite": suite,
            "status": "passed" if passed else "failed",
            "groups": self.groups,
            "incomplete_groups": incomplete,
            "failed_test_ids": sorted(self.failed_ids),
            "collection_errors": self.collection_errors,
            "limitations": [
                "Deterministic synthetic regressions, not proof of universal model safety.",
                "English injection/grounding; broader Sinhala/Tamil safety remains Sprint 3.",
                "Multilingual PII payloads and Unicode preservation are tested separately.",
                "No Redis implementation is present in these services; Redis is not certified.",
                "No live AI, approved corpus calibration or deployed acceptance is included.",
            ],
        }


def markdown(report):
    lines = [
        "### GA-223 safety: " + report["suite"],
        "",
        "Result: **" + report["status"] + "**",
        "",
        "| Group | Collected | Passed | Failed | Skipped |",
        "| --- | --- | --- | --- | --- |",
    ]
    for group, counts in report["groups"].items():
        if not re.fullmatch(r"[a-z-]+", group):
            raise ValueError("Invalid report group")
        values = [
            str(counts[name]) for name in ("collected", "passed", "failed", "skipped")
        ]
        lines.append("| " + group + " | " + " | ".join(values) + " |")
    lines.extend(
        ["", "Failures are identified by hashed test IDs in the JSON report.", ""]
    )
    lines.extend("- " + limitation for limitation in report["limitations"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True, choices=tuple(SUITES))
    parser.add_argument("--console-only", action="store_true")
    args = parser.parse_args()
    if Path.cwd().resolve() != SERVICE_PATHS[args.suite].resolve():
        parser.exit(2, "Run from the selected service directory.\n")
    groups = SUITES[args.suite]
    results = SafetyResults(groups)
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["OTEL_SDK_DISABLED"] = "true"
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ.pop("PYTEST_ADDOPTS", None)
    files = [path for paths in groups.values() for path in paths]

    # Discard captured test details. Even third-party exceptions must produce
    # only a failed summary, without forwarding their original message.

    try:
        with redirect_stdout(DiscardOutput()), redirect_stderr(DiscardOutput()):
            code = int(
                pytest.main(
                    [*files, "-p", "no:cacheprovider", "-p", "no:terminal"],
                    plugins=[results],
                )
            )
    except Exception:  # noqa: BLE001
        code = 2
        results.collection_errors += 1
    report = results.report(args.suite, code)
    summary = markdown(report)
    outputs = (
        ()
        if args.console_only
        else (
            ("safety-results.json", json.dumps(report, indent=2)),
            ("safety-summary.md", summary),
        )
    )
    for name, content in outputs:
        path = Path.cwd() / name
        if path.is_symlink():
            parser.exit(2, "Refusing linked report output.\n")
        path.write_text(content, encoding="utf-8")
    print(summary)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
