"""Test experiment safeguards without installing or loading optional NLI models."""

import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import benchmark_grounding as module
from scripts.evaluate_grounding import DEFAULT_FIXTURE, read_json


@pytest.mark.parametrize(
    "logits, threshold",
    [([1, 2], 0.9), ([1, float("nan"), 2], 0.9), ([1, 2, 3], 1), ([1, 2, 3], 0)],
)
def test_invalid_outputs_or_cutoffs_cannot_become_acceptance(logits, threshold):
    with pytest.raises(ValueError):
        module.entailment(logits, threshold)


def test_uncertain_or_contradictory_classification_is_rejected():
    assert module.entailment([0, 0, 0], 0.2)[0] is False
    assert module.entailment([8, 0, 1], 0.9)[0] is False
    assert module.entailment([0, 8, 1], 0.9)[0] is True


def test_large_finite_logits_do_not_overflow():
    accepted, score = module.entailment([100000, 100010, 100001], 0.9)
    assert accepted is True
    assert 0.9 < score <= 1


@pytest.fixture
def model_files(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"id2label": module.LABELS}), encoding="utf-8")
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    (tmp_path / "model.onnx").write_bytes(b"synthetic model data, never loaded")
    manifest = {
        "model": "cross-encoder/nli-MiniLM2-L6-H768",
        "revision": "1" * 40,
        "sha256": {
            name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
            for name in ("config.json", "tokenizer.json", "model.onnx")
        },
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # Isolate the model's synthetic files while keeping real fixture reads bounded.

    def synthetic_json(path):
        target = path.resolve(strict=True)
        target.relative_to(tmp_path.resolve())
        return json.loads(target.read_text(encoding="utf-8"))

    monkeypatch.setattr(module, "read_json", synthetic_json)
    return tmp_path


def test_manifest_records_are_verified_before_model_loading(model_files):
    assert module.check_model_files(model_files)["revision"] == "1" * 40
    (model_files / "model.onnx").write_bytes(b"changed data")
    with pytest.raises(ValueError):
        module.check_model_files(model_files)


def test_unknown_label_order_fails_even_if_file_hash_matches(model_files):
    (model_files / "config.json").write_text("{}", encoding="utf-8")
    path = model_files / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["sha256"]["config.json"] = hashlib.sha256(b"{}").hexdigest()
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        module.check_model_files(model_files)


@pytest.fixture
def fake_runtime(monkeypatch):
    tokenizer = SimpleNamespace(no_truncation=lambda: None, no_padding=lambda: None)
    fake_ort = SimpleNamespace(
        SessionOptions=SimpleNamespace,
        InferenceSession=lambda *args, **kwargs: object(),
        __version__="synthetic",
    )
    fake_tokenizers = SimpleNamespace(
        Tokenizer=SimpleNamespace(from_file=lambda path: tokenizer),
        __version__="synthetic",
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "tokenizers", fake_tokenizers)


@pytest.mark.parametrize("bidirectional", [False, True])
def test_reverse_check_uses_reversed_inputs_and_can_reject_a_forward_match(
    model_files, monkeypatch, bidirectional, fake_runtime
):
    calls = []

    def predict(session, unused_tokenizer, premise, claim):
        calls.append((premise, claim))
        return [0, 8, 0] if premise == "Source passage." else [8, 0, 0]

    monkeypatch.setattr(module, "predict", predict)
    fixture = read_json(DEFAULT_FIXTURE)
    fixture["cases"] = [
        {
            "id": "synthetic-rewrite",
            "category": "synthetic",
            "passage": "Source passage.",
            "claim": "Rewritten claim.",
            "supported": True,
        }
    ]
    report = module.benchmark(fixture, model_files, 0.9, 1, bidirectional)
    assert report["evaluation"]["counts"]["supported_accepted"] == int(
        not bidirectional
    )
    if bidirectional:
        assert ("Rewritten claim.", "Source passage.") in calls
    else:
        assert len(calls) == 2
    assert "Source passage." not in json.dumps(report)


def test_failed_fact_check_skips_model_inference_after_warmup(
    model_files, monkeypatch, fake_runtime
):
    calls = []

    def predict(*args):
        calls.append(True)
        return [0, 8, 0]

    monkeypatch.setattr(module, "predict", predict)
    fixture = read_json(DEFAULT_FIXTURE)
    fixture["cases"] = [
        {
            "id": "synthetic-fee",
            "category": "synthetic",
            "passage": "The fee is LKR 100.",
            "claim": "The fee is LKR 200.",
            "supported": False,
        }
    ]
    report = module.benchmark(fixture, model_files, 0.9, 3, True, True)
    assert len(calls) == 1
    assert report["critical_fact_rejected_ids"] == ["synthetic-fee"]
    assert report["scores"][0]["entailment_probability"] is None
    assert report["performance"]["model_checked_pairs"] is None
    assert report["evaluation"]["counts"]["unsupported_accepted"] == 0


def test_oversized_pair_is_rejected_without_running_model(monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace())
    tokenizer = SimpleNamespace(encode=lambda *args: SimpleNamespace(ids=[1] * 513))
    with pytest.raises(ValueError):
        module.predict(object(), tokenizer, "source", "claim")


def test_cli_backend_failure_does_not_echo_content(monkeypatch, capsys):
    def broken(*args):
        raise RuntimeError("synthetic-private-value")

    monkeypatch.setattr(module, "benchmark", broken)
    monkeypatch.setattr(
        sys,
        "argv",
        ["benchmark_grounding", "--model-directory", ".", "--threshold", "0.9"],
    )
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "synthetic-private-value" not in output.err
