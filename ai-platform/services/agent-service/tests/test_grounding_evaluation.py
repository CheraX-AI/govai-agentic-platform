"""Exercise the GA-222 English baseline without models, databases or network calls."""

import copy
import json
import sys

import pytest

from scripts import evaluation_files
from scripts.evaluate_grounding import (
    DEFAULT_FIXTURE,
    Fixture,
    evaluate,
    fixture_digest,
    main,
    read_json,
)


@pytest.fixture
def fixture():
    return read_json(DEFAULT_FIXTURE)


def observations(fixture):
    return {
        "validator": "synthetic-candidate",
        "fixture_sha256": fixture_digest(Fixture.model_validate(fixture)),
        "cases": [
            {"id": row["id"], "accepted": row["supported"]} for row in fixture["cases"]
        ],
    }


def test_baseline_separates_real_rejections_from_unimplemented_paraphrase_support(
    fixture,
):
    report = evaluate(fixture)
    assert report["counts"] == {
        "supported_accepted": 7,
        "supported_rejected": 7,
        "unsupported_accepted": 0,
        "unsupported_rejected": 14,
    }
    assert all(
        case_id.endswith("-rewrite") for case_id in report["supported_rejected_ids"]
    )
    serialized = json.dumps(report)
    for row in fixture["cases"]:
        assert row["passage"] not in serialized
        assert row["claim"] not in serialized


def test_saved_candidate_decisions_are_diagnostic_not_runtime_approval(fixture):
    report = evaluate(fixture, observations(fixture))
    assert report["counts"]["supported_accepted"] == 14
    assert report["counts"]["unsupported_rejected"] == 14
    assert report["status"] == "diagnostic_only_no_runtime_configuration_written"
    assert report["fixture_review_status"] == "draft_synthetic_requires_team_review"


def test_candidate_unsafe_acceptance_is_reported_separately(fixture):
    rows = observations(fixture)
    wrong = next(row for row in rows["cases"] if row["id"] == "age-removed")
    wrong["accepted"] = True
    report = evaluate(fixture, rows)
    assert report["unsupported_accepted_ids"] == ["age-removed"]
    assert report["counts"]["unsupported_accepted"] == 1


def test_separate_examples_are_disjoint_and_keep_the_extractive_baseline(fixture):
    holdout = read_json(DEFAULT_FIXTURE.with_name("grounding_english_holdout.json"))
    assert not (
        {case["id"] for case in fixture["cases"]}
        & {case["id"] for case in holdout["cases"]}
    )
    assert evaluate(holdout)["counts"] == {
        "supported_accepted": 6,
        "supported_rejected": 6,
        "unsupported_accepted": 0,
        "unsupported_rejected": 12,
    }


@pytest.mark.parametrize(
    "change", ["missing", "duplicate", "unknown", "boolean", "revision"]
)
def test_incomplete_ambiguous_or_stale_candidate_decisions_fail(fixture, change):
    rows = observations(fixture)
    if change == "missing":
        rows["cases"].pop()
    elif change == "duplicate":
        rows["cases"].append(copy.deepcopy(rows["cases"][0]))
    elif change == "unknown":
        rows["cases"][0]["id"] = "unknown-case"
    elif change == "boolean":
        rows["cases"][0]["accepted"] = "false"
    else:
        rows["fixture_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        evaluate(fixture, rows)


def test_duplicate_fixture_ids_fail(fixture):
    fixture["cases"].append(copy.deepcopy(fixture["cases"][0]))
    with pytest.raises(ValueError):
        evaluate(fixture)


def test_changed_expectation_cannot_reuse_previous_observations(fixture):
    rows = observations(fixture)
    fixture["cases"][0]["supported"] = False
    with pytest.raises(ValueError):
        evaluate(fixture, rows)


def test_cli_fails_on_unsafe_acceptance_without_printing_claims(
    fixture, tmp_path, monkeypatch, capsys
):
    rows = observations(fixture)
    wrong = next(row for row in rows["cases"] if row["id"] == "fee-amount")
    wrong["accepted"] = True
    path = tmp_path / "decisions.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    fixture_path = tmp_path / "fixture.json"
    fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
    monkeypatch.setattr(evaluation_files, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", [
        "evaluate_grounding", "--results", str(path), "--fixture", str(fixture_path)
    ])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["unsupported_accepted_ids"] == ["fee-amount"]


@pytest.mark.parametrize(
    "raw", ['{"cases": [], "cases": []}', '{"secret": "synthetic-private"}']
)
def test_cli_invalid_input_never_echoes_values(raw, tmp_path, monkeypatch, capsys):
    path = tmp_path / "invalid.json"
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(evaluation_files, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["evaluate_grounding", "--fixture", str(path)])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "synthetic-private" not in output.err
