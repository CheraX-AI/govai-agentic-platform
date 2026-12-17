"""Verify GA-223 cannot turn missing, skipped or leaking failures into a green report."""

import json
import sys
from types import SimpleNamespace

import pytest

from scripts import check_safety
from scripts.check_safety import DiscardOutput, SafetyResults, markdown


def setup_results(tmp_path):
    path = tmp_path / "test_synthetic.py"
    results = SafetyResults({"privacy": [str(path)]})
    results.pytest_collection_modifyitems(
        [SimpleNamespace(path=path, nodeid=outcome(path).nodeid)]
    )
    return results, path


def outcome(path, *, failed=False, skipped=False, when="call"):
    return SimpleNamespace(
        nodeid=str(path) + "::test_private[synthetic@example.test]",
        failed=failed,
        skipped=skipped,
        when=when,
        longrepr="synthetic-private-token citizen input traceback",
        sections=[("log", "synthetic-private-token")],
    )


def test_failed_assertion_details_and_parameter_values_do_not_enter_reports(tmp_path):
    results, path = setup_results(tmp_path)
    results.pytest_runtest_logreport(outcome(path, failed=True))
    report = results.report("agent", 1)
    wire = json.dumps(report) + markdown(report)
    assert report["status"] == "failed"
    assert len(report["failed_test_ids"]) == 1
    for value in (
        "synthetic@example.test",
        "synthetic-private-token",
        "traceback",
        str(path),
    ):
        assert value not in wire


def test_success_requires_every_required_group_to_collect_and_pass(tmp_path):
    results, path = setup_results(tmp_path)
    assert results.report("agent", 0)["status"] == "failed"
    results.pytest_runtest_logreport(outcome(path))
    assert results.report("agent", 0)["status"] == "passed"
    assert results.report("agent", 5)["status"] == "failed"


def test_skipped_or_expected_failure_does_not_count_as_safety_acceptance(tmp_path):
    results, path = setup_results(tmp_path)
    results.pytest_runtest_logreport(outcome(path, skipped=True))
    report = results.report("agent", 0)
    assert report["status"] == "failed"
    assert report["groups"]["privacy"]["skipped"] == 1


def test_teardown_failure_cannot_hide_behind_successful_call(tmp_path):
    results, path = setup_results(tmp_path)
    results.pytest_runtest_logreport(outcome(path))
    results.pytest_runtest_logreport(outcome(path, failed=True, when="teardown"))
    assert results.report("agent", 0)["status"] == "failed"


def test_collection_failure_is_reported_without_exception_text(tmp_path):
    results, _ = setup_results(tmp_path)
    results.pytest_collectreport(
        SimpleNamespace(failed=True, longrepr="synthetic-private-token")
    )
    report = results.report("agent", 2)
    assert report["collection_errors"] == 1
    assert "synthetic-private-token" not in json.dumps(report)


def test_console_sink_discards_all_content():
    sink = DiscardOutput()
    assert sink.write("synthetic-private-token") == 23
    sink.flush()


def test_unknown_file_fails_the_report(tmp_path):
    results, _ = setup_results(tmp_path)
    results.pytest_runtest_logreport(outcome(tmp_path / "unexpected.py"))
    assert results.report("agent", 0)["status"] == "failed"


def test_shared_node_id_uses_collected_path_instead_of_service_working_directory(
    tmp_path,
):
    path = tmp_path / "shared/test_privacy.py"
    results = SafetyResults({"shared-masking": [str(path)]})
    nodeid = "shared/test_privacy.py::test_masking"
    results.pytest_collection_modifyitems([SimpleNamespace(path=path, nodeid=nodeid)])
    report = outcome(path)
    report.nodeid = nodeid
    results.pytest_runtest_logreport(report)
    assert results.report("agent", 0)["status"] == "passed"


@pytest.mark.parametrize(
    "raises", [False, True], ids=["assertion-failure", "runner-error"]
)
def test_main_emits_only_safe_failure_summary(tmp_path, monkeypatch, capsys, raises):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(check_safety.SERVICE_PATHS, "agent", tmp_path)
    monkeypatch.setitem(
        check_safety.SUITES, "agent", {"privacy": ["test_synthetic.py"]}
    )
    monkeypatch.setattr(sys, "argv", ["check_safety.py", "--suite", "agent"])
    for name in (
        "LANGSMITH_TRACING",
        "LANGCHAIN_TRACING_V2",
        "OTEL_SDK_DISABLED",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
        "PYTEST_ADDOPTS",
    ):
        monkeypatch.setenv(name, "synthetic-test-setting")

    def fail_safely(arguments, plugins):
        assert arguments[-4:] == ["-p", "no:cacheprovider", "-p", "no:terminal"]
        print("synthetic-private-token")
        print("synthetic-private-token", file=sys.stderr)
        if raises:
            raise RuntimeError("synthetic-private-token")
        result = plugins[0]
        path = tmp_path / "test_synthetic.py"
        result.pytest_collection_modifyitems(
            [SimpleNamespace(path=path, nodeid=outcome(path).nodeid)]
        )
        result.pytest_runtest_logreport(outcome(path, failed=True))
        return 1

    monkeypatch.setattr(check_safety.pytest, "main", fail_safely)
    assert check_safety.main() == 1
    console = capsys.readouterr()
    report = json.loads((tmp_path / "safety-results.json").read_text())
    summary = (tmp_path / "safety-summary.md").read_text()
    assert report["status"] == "failed"
    for value in ("synthetic-private-token", "synthetic@example.test", str(tmp_path)):
        assert value not in console.out + console.err + json.dumps(report) + summary
