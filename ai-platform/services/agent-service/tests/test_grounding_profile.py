"""Check profiling bounds and accounting without optional models or networking."""

from types import SimpleNamespace

import pytest

from scripts import profile_grounding as module


class SyntheticTokenizer:
    def encode(self, first, second):
        return SimpleNamespace(
            ids=list(range(len(first.split()) + len(second.split()) + 3))
        )


@pytest.mark.parametrize("target", [96, 256, 480])
def test_generated_pairs_stay_within_reported_token_budget(target):
    tokenizer = SyntheticTokenizer()
    source, claim = module.sized_pair(tokenizer, target)
    size = len(tokenizer.encode(source, claim).ids)
    assert size <= target
    assert source and claim
    assert len(source) <= 12000 and len(claim) <= 12000


@pytest.mark.parametrize("target", [0, 31, 513])
def test_out_of_range_token_target_is_rejected(target):
    with pytest.raises(ValueError):
        module.sized_pair(SyntheticTokenizer(), target)


def test_a_non_growing_tokenizer_cannot_create_an_infinite_workload():
    tokenizer = SimpleNamespace(encode=lambda *args: SimpleNamespace(ids=[]))
    with pytest.raises(ValueError):
        module.sized_pair(tokenizer, 96)


def test_full_claim_work_is_measured_even_when_the_model_rejects(monkeypatch):
    calls = []

    def predict(*args):
        calls.append(True)
        return [8, 0, 0]

    monkeypatch.setattr(module, "predict", predict)
    monkeypatch.setattr(module.time, "perf_counter", iter([10.1, 10.4]).__next__)
    result = module.validate_workload(
        {"session": object(), "tokenizer": object()},
        ("Source.", "Claim."),
        8,
        0.9,
        10.0,
    )
    assert len(calls) == 16
    assert result["accepted_claims"] == 0
    assert result["queue_ms"] == pytest.approx(100)
    assert result["service_ms"] == pytest.approx(300)
    assert result["total_ms"] == pytest.approx(400)


@pytest.mark.parametrize("claims", [0, 9])
def test_workload_claim_limit_matches_the_existing_grounding_contract(claims):
    with pytest.raises(ValueError):
        module.validate_workload({}, ("source", "claim"), claims, 0.9, 0.0)


def test_profile_reports_actual_requests_and_performs_no_source_serialization(
    monkeypatch,
):
    monkeypatch.setattr(module, "predict", lambda *args: [0, 8, 0])
    runtime = {
        "model": {"model": "synthetic"},
        "tokenizer": SyntheticTokenizer(),
        "session": object(),
        "onnxruntime": "synthetic",
        "tokenizers": "synthetic",
    }
    report = module.profile(runtime, repeats=1)
    assert len(report["rows"]) == 18
    for row in report["rows"]:
        assert row["samples"] == row["concurrent_requests"]
        assert row["accepted_claims"] == row["samples"] * row["claims_per_request"]
    assert "passage" not in report and "claim" not in report


def test_extractive_reference_builds_citations_without_model_calls(monkeypatch):
    def forbidden(*args):
        raise AssertionError("Model must not run in extractive reference mode")

    monkeypatch.setattr(module, "predict", forbidden)
    result = module.validate_extractive_workload(
        {}, (module.SOURCE_SENTENCE, module.CLAIM_SENTENCE), 8, None, 0.0
    )
    assert result["accepted_claims"] == 8


@pytest.mark.parametrize("claims", [0, 9])
def test_extractive_reference_rejects_invalid_claim_counts(claims):
    with pytest.raises(ValueError):
        module.validate_extractive_workload({}, ("source", "claim"), claims, None, 0.0)


@pytest.mark.parametrize("repeats", [0, 11])
def test_profile_refuses_unbounded_repeat_counts(repeats):
    with pytest.raises(ValueError):
        module.profile({}, repeats=repeats)
