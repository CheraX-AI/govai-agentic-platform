"""Measure a bounded synthetic validation workload with a resident local model."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from app.agents.knowledge_agent.grounding import validate_grounded_answer
from app.agents.knowledge_agent.grounding_facts import preserves_critical_facts
from scripts.benchmark_grounding import (
    MAX_PAIR_TOKENS,
    entailment,
    load_candidate,
    predict,
    timing_summary,
)
from scripts.evaluation_files import json_path

# All generated inputs are fictional. This measures validation work only,
# without retrieval, generation, citizen records, API endpoints or deployment changes.

SOURCE_SENTENCE = "The fictional office provides guidance about synthetic services."
CLAIM_SENTENCE = "The fictional office offers guidance about synthetic services."


def sized_pair(tokenizer, target):
    if not 32 <= target <= MAX_PAIR_TOKENS:
        raise ValueError("Invalid token target")
    source = ""
    claim = ""
    for _ in range(MAX_PAIR_TOKENS):
        next_source = (source + " " + SOURCE_SENTENCE).strip()
        next_claim = (claim + " " + CLAIM_SENTENCE).strip()
        size = max(
            len(tokenizer.encode(next_source, next_claim).ids),
            len(tokenizer.encode(next_claim, next_source).ids),
        )
        if size > target:
            break
        source = next_source
        claim = next_claim
    else:
        raise ValueError("Tokenizer did not reach a bounded input size")
    if not source:
        raise ValueError("Token target too small")
    return source, claim


def validate_workload(runtime, pair, claims, threshold, submitted):
    """Check every claim to expose full work cost, even when one is rejected."""

    if not 1 <= claims <= 8:
        raise ValueError("Invalid claim count")
    started = time.perf_counter()
    source, claim = pair
    supported = 0
    for _ in range(claims):
        if not preserves_critical_facts(source, claim):
            raise ValueError("Invalid synthetic workload")
        forward = predict(runtime["session"], runtime["tokenizer"], source, claim)
        reverse = predict(runtime["session"], runtime["tokenizer"], claim, source)
        accepted = (
            entailment(forward, threshold)[0] and entailment(reverse, threshold)[0]
        )
        supported += int(accepted)
    finished = time.perf_counter()
    return {
        "queue_ms": (started - submitted) * 1000,
        "service_ms": (finished - started) * 1000,
        "total_ms": (finished - submitted) * 1000,
        "accepted_claims": supported,
    }


def validate_extractive_workload(_runtime, pair, claims, _threshold, submitted):
    if not 1 <= claims <= 8:
        raise ValueError("Invalid claim count")
    started = time.perf_counter()
    source, _ = pair
    evidence = [
        {
            "chunk_id": f"synthetic:{number}",
            "document_id": "synthetic-v1",
            "text": source,
            "document_title": "Fictional profile document",
            "page_number": 1,
            "publication_status": "published",
            "verification_status": "reviewed",
            "document_date": "2026-01-01",
        }
        for number in range(claims)
    ]
    raw = json.dumps(
        {
            "claims": [
                {"text": source, "source_ids": [record["chunk_id"]]}
                for record in evidence
            ]
        }
    )
    answer = validate_grounded_answer(raw, evidence, today=date(2026, 12, 6))
    if len(answer.sources) != claims:
        raise ValueError("Invalid synthetic reference workload")
    finished = time.perf_counter()
    return {
        "queue_ms": (started - submitted) * 1000,
        "service_ms": (finished - started) * 1000,
        "total_ms": (finished - submitted) * 1000,
        "accepted_claims": claims,
    }


def profile(runtime, repeats=3, progress=None, extractive=False):
    if not 1 <= repeats <= 10:
        raise ValueError("Invalid repeats")
    small = sized_pair(runtime["tokenizer"], 96)
    check = validate_extractive_workload if extractive else validate_workload
    check(runtime, small, 1, 0.9, time.perf_counter())
    rows = []
    for concurrency in (1, 2):
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            for target in (96, 256, 480):
                pair = sized_pair(runtime["tokenizer"], target)
                scored_pair = (pair[0], pair[0]) if extractive else pair
                pair_tokens = max(
                    len(runtime["tokenizer"].encode(*scored_pair).ids),
                    len(runtime["tokenizer"].encode(*reversed(scored_pair)).ids),
                )
                for claims in (1, 4, 8):
                    observations = []
                    for _ in range(repeats):
                        futures = [
                            executor.submit(
                                check,
                                runtime,
                                pair,
                                claims,
                                0.9,
                                time.perf_counter(),
                            )
                            for _ in range(concurrency)
                        ]
                        observations.extend(future.result() for future in futures)
                    row = {
                        "pair_tokens": pair_tokens,
                        "source_characters": len(scored_pair[0]),
                        "claim_characters": len(scored_pair[1]),
                        "claims_per_request": claims,
                        "concurrent_requests": concurrency,
                        "samples": len(observations),
                        "queue": timing_summary(
                            [value["queue_ms"] for value in observations]
                        ),
                        "service": timing_summary(
                            [value["service_ms"] for value in observations]
                        ),
                        "total": timing_summary(
                            [value["total_ms"] for value in observations]
                        ),
                        "accepted_claims": sum(
                            value["accepted_claims"] for value in observations
                        ),
                    }
                    rows.append(row)
                    if progress:
                        progress(row)
    return {
        "model": runtime["model"],
        "onnxruntime": runtime["onnxruntime"],
        "tokenizers": runtime["tokenizers"],
        "threads_per_session": 1,
        "experimental_threshold": None if extractive else 0.9,
        "mode": "extractive-reference" if extractive else "experimental-paraphrase",
        "rows": rows,
        "limitations": (
            "Synthetic repeated sentences, validation stage only on this computer. "
            "Experimental mode checks all claims even after a model rejection. "
            "The extractive reference verifies copied text, not free paraphrases. "
            "Sample percentiles are exploratory, not stable production p95 or guarantees. "
            "No corpus approval, semantic acceptance or runtime latency budget is established."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--extractive-only", action="store_true")
    args = parser.parse_args()
    try:
        output = json_path(args.output, output=True)
        runtime = load_candidate(args.model_directory)
        report = profile(
            runtime,
            args.repeats,
            lambda row: print(json.dumps(row), flush=True),
            args.extractive_only,
        )
        with output.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(report, indent=2))
    except Exception:  # noqa: BLE001

        # Keep model backend exceptions, paths and prompt content out of diagnostics.

        parser.exit(
            2, "Local validation profile failed; check inputs and dependencies.\n"
        )


if __name__ == "__main__":
    main()
