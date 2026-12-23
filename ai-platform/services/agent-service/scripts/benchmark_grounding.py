"""Benchmark a predownloaded English NLI model without external inference calls."""

import argparse
import hashlib
import json
import math
import statistics
import time
from pathlib import Path

from app.agents.knowledge_agent.grounding_facts import preserves_critical_facts
from scripts.evaluate_grounding import (
    DEFAULT_FIXTURE,
    Fixture,
    evaluate,
    fixture_digest,
    read_json,
)

# This is an offline experiment, never imported by the citizen request path.
# The model directory contains data files only; nothing downloads automatically.

MAX_PAIR_TOKENS = 512
LABELS = {"0": "contradiction", "1": "entailment", "2": "neutral"}
CANDIDATES = {
    "cross-encoder/nli-MiniLM2-L6-H768": "minilm",
    "cross-encoder/nli-deberta-v3-base": "deberta",
}


def entailment(logits, threshold):
    """Require a finite three-way result and an explicit experimental cutoff."""

    if not math.isfinite(threshold) or not 0 < threshold < 1:
        raise ValueError("Invalid threshold")
    if len(logits) != 3 or any(not math.isfinite(value) for value in logits):
        raise ValueError("Invalid model result")
    maximum = max(logits)
    scores = [math.exp(value - maximum) for value in logits]
    total = sum(scores)
    probability = scores[1] / total
    accepted = probability >= threshold and logits[1] > max(logits[0], logits[2])
    return accepted, probability


def check_model_files(directory):
    manifest = read_json(directory / "manifest.json")
    if manifest.get("model") not in CANDIDATES:
        raise ValueError("Unexpected candidate")
    revision = manifest.get("revision", "")
    if len(revision) != 40 or any(char not in "0123456789abcdef" for char in revision):
        raise ValueError("Missing revision")
    for name in ("config.json", "tokenizer.json", "model.onnx"):
        with (directory / name).open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != manifest["sha256"][name]:
            raise ValueError("Candidate file changed")
    config = read_json(directory / "config.json")
    if config.get("id2label") != LABELS:
        raise ValueError("Unexpected label order")
    return manifest


def predict(session, tokenizer, passage, claim):
    import numpy as np

    # The direction matters: retrieved passage is the premise, answer is the claim.
    # Never truncate a condition or negation to make an oversized pair fit.

    pair = tokenizer.encode(passage, claim)
    if len(pair.ids) > MAX_PAIR_TOKENS:
        raise ValueError("Pair exceeds model context")
    inputs = {
        "input_ids": np.asarray([pair.ids], dtype=np.int64),
        "attention_mask": np.asarray([pair.attention_mask], dtype=np.int64),
        "token_type_ids": np.asarray([pair.type_ids], dtype=np.int64),
    }
    names = {value.name for value in session.get_inputs()}
    if not names or names - set(inputs):
        raise ValueError("Unknown model input")
    output = session.run(None, {name: inputs[name] for name in names})
    if len(output) != 1 or output[0].shape != (1, 3):
        raise ValueError("Unexpected output shape")
    return output[0][0].tolist()


def timing_summary(values):
    if not values:
        return None
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(sorted(values)[math.ceil(len(values) * 0.95) - 1], 3),
    }


def load_candidate(directory):
    """Load local model data once; return the resident CPU candidate and its identity."""

    manifest = check_model_files(directory)

    # Optional experiment dependencies are deliberately absent from app requirements.

    import onnxruntime as ort
    import tokenizers

    started = time.perf_counter()
    tokenizer = tokenizers.Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(directory / "model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    startup_ms = (time.perf_counter() - started) * 1000
    return {
        "model": manifest,
        "tokenizer": tokenizer,
        "session": session,
        "startup_ms": startup_ms,
        "onnxruntime": ort.__version__,
        "tokenizers": tokenizers.__version__,
    }


def benchmark(
    fixture, directory, threshold, repeats=3, bidirectional=False, critical_facts=False
):
    """Measure CPU inference separately from startup, without changing runtime."""

    fixture = Fixture.model_validate(fixture)
    if not math.isfinite(threshold) or not 0 < threshold < 1 or not 1 <= repeats <= 10:
        raise ValueError("Invalid benchmark options")
    runtime = load_candidate(directory)
    manifest = runtime["model"]
    tokenizer = runtime["tokenizer"]
    session = runtime["session"]
    first = fixture.cases[0]
    predict(session, tokenizer, first.passage, first.claim)

    rows = []
    timings = []
    model_timings = []
    rejected_timings = []
    scores = []
    critical_rejected = []
    for case in fixture.cases:
        decisions = []
        probabilities = []
        if critical_facts and not preserves_critical_facts(case.passage, case.claim):
            critical_rejected.append(case.id)
        for _ in range(repeats):
            started = time.perf_counter()
            if critical_facts and not preserves_critical_facts(
                case.passage, case.claim
            ):
                timings.append((time.perf_counter() - started) * 1000)
                rejected_timings.append(timings[-1])
                decisions.append(False)
                continue
            logits = predict(session, tokenizer, case.passage, case.claim)
            accepted, probability = entailment(logits, threshold)
            if bidirectional:
                reverse = predict(session, tokenizer, case.claim, case.passage)
                reverse_accepted, reverse_probability = entailment(reverse, threshold)
                accepted = accepted and reverse_accepted
                probability = min(probability, reverse_probability)
            timings.append((time.perf_counter() - started) * 1000)
            model_timings.append(timings[-1])
            decisions.append(accepted)
            probabilities.append(probability)
        if len(set(decisions)) != 1:
            raise ValueError("Unstable candidate decisions")
        rows.append({"id": case.id, "accepted": decisions[0]})
        scores.append(
            {
                "id": case.id,
                "entailment_probability": round(min(probabilities), 6)
                if probabilities
                else None,
            }
        )

    mode = "bidirectional" if bidirectional else "directional"
    if critical_facts:
        mode += "-critical-facts"
    observations = {
        "validator": CANDIDATES[manifest["model"]] + "-" + mode,
        "fixture_sha256": fixture_digest(fixture),
        "cases": rows,
    }
    return {
        "evaluation": evaluate(fixture.model_dump(), observations),
        "model": manifest,
        "experimental_threshold": threshold,
        "bidirectional": bidirectional,
        "critical_fact_checks": critical_facts,
        "critical_fact_rejected_ids": critical_rejected,
        "scores": scores,
        "performance": {
            "onnxruntime": runtime["onnxruntime"],
            "tokenizers": runtime["tokenizers"],
            "provider": "CPUExecutionProvider",
            "threads": 1,
            "repeats_per_case": repeats,
            "startup_ms_excluding_imports_and_hashing": round(runtime["startup_ms"], 3),
            "model_checked_pairs": timing_summary(model_timings),
            "critical_rejected_pairs": timing_summary(rejected_timings),
            "warm_pair_median_ms": round(statistics.median(timings), 3),
            "warm_pair_p95_ms": round(
                sorted(timings)[math.ceil(len(timings) * 0.95) - 1], 3
            ),
        },
        "limitations": (
            "Short synthetic pairs on this computer only, not VM or full request latency. "
            "Threshold is experimental; scores are not calibrated probabilities of truth. "
            "No production configuration was written."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--threshold", type=float, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--bidirectional", action="store_true")
    parser.add_argument("--critical-facts", action="store_true")
    args = parser.parse_args()
    try:
        report = benchmark(
            read_json(args.fixture),
            args.model_directory,
            args.threshold,
            args.repeats,
            args.bidirectional,
            args.critical_facts,
        )
    except Exception:  # noqa: BLE001

        # Model libraries can put inputs and local paths in their exceptions.
        # Do not echo those details or raw examples into the diagnostic report.

        parser.exit(
            2, "Grounding benchmark failed; check local files and dependencies.\n"
        )
    print(json.dumps(report, indent=2))
    if report["evaluation"]["counts"]["unsupported_accepted"]:
        parser.exit(1)


if __name__ == "__main__":
    main()
