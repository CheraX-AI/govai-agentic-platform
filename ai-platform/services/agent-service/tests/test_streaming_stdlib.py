"""Dependency-free algorithm checks using real function ASTs, not framework integration.
Run: python tests/test_streaming_stdlib.py
The FastAPI/LangGraph integration suite remains tests/test_streaming.py.
"""

import ast
import contextlib
import json
import logging
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


class Failure(Exception):
    pass


def definitions(path, names, namespace):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    selected = ast.Module(
        body=[
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
        ],
        type_ignores=[],
    )
    # Only selected definitions from fixed repository files are executed, never user text.
    exec(compile(selected, str(path), "exec"), namespace)  # noqa: S102
    return namespace


class StreamingAlgorithms(unittest.TestCase):
    def test_split_citation_policy_and_coalescing(self):
        for raw in [
            "One [1] answer",
            "One [1, 2] answer",
            "English [2] example €",
            "One [",
            "One [12",
            "One [abc",
            "A" * 4000,
        ]:
            with self.subTest(raw=raw[:20]):

                def stream(provider, messages, publish, config=None, raw=raw):
                    for end in range(1, len(raw) + 1):
                        publish(raw[:end])
                    return raw.strip()

                scope = SimpleNamespace(
                    department_id=None, service_id=None, scope_id="synthetic"
                )
                ns = definitions(
                    "app/agents/knowledge_agent/agent.py",
                    {"KnowledgeAgent", "remove_citations", "stable_partial_text"},
                    {
                        "re": re,
                        "CITATION_PATTERN": re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]"),
                        "MIN_SEARCH_LENGTH": 3,
                        "AVAILABLE_DOCUMENTS_SCOPE": scope,
                        "PROMPT_VERSION": "synthetic",
                        "logger": logging.getLogger("synthetic"),
                        "KnowledgeAnswer": lambda **kwargs: SimpleNamespace(**kwargs),
                        "clean_question": lambda s: s,
                        "build_rag_messages": lambda *args: [],
                        "build_trace_config": lambda *args: None,
                        "stream_llm": stream,
                        "LLMError": Failure,
                        # The merged answer() also takes a deadline and a rewritten search query; neither changes streaming
                        "unlimited": lambda: SimpleNamespace(
                            step=lambda name: contextlib.nullcontext(),
                            remaining=lambda: float("inf"),
                        ),
                        "build_search_query": lambda question, search_query=None, context=None: (
                            question
                        ),
                        "SAVE_RESERVE_SECONDS": 2,
                        "ANSWER_MIN_SECONDS": 6,
                    },
                )
                rag = SimpleNamespace(retrieve=lambda *args, **kwargs: [object()])
                output = []
                answer = ns["KnowledgeAgent"](None, rag, scope).answer(
                    "Synthetic question", on_text=output.append
                )
                self.assertEqual("".join(output), ns["remove_citations"](raw))
                self.assertEqual(answer.answer, "".join(output))
                self.assertLess(len(output), 2048)

    def test_provider_closes_on_consumer_failure(self):
        closed = []

        def stream(*args, **kwargs):
            try:
                yield SimpleNamespace(text="First")
                yield SimpleNamespace(text=" second")
            finally:
                closed.append(True)

        # This isolated check tests iterator cleanup, not masking. Real SDK payload
        # privacy is tested separately in test_pii_boundary.py.
        ns = definitions(
            "app/llm/provider.py",
            {"stream_llm"},
            {
                "LLMError": Failure,
                "to_llm_error": lambda error: error,
                "prepare_messages": lambda messages: messages,
                "prepare_config": lambda config: config,
            },
        )
        provider = SimpleNamespace(chat_model=SimpleNamespace(stream=stream))
        output = []
        self.assertEqual(ns["stream_llm"](provider, [], output.append), "First second")
        self.assertEqual(output, ["First", "First second"])

        def fail(text):
            raise Failure("consumer closed")

        with self.assertRaises(Failure):
            ns["stream_llm"](provider, [], fail)
        self.assertEqual(len(closed), 2)

    def test_wire_error_and_final_integrity(self):
        ns = definitions(
            "app/api/streaming.py",
            {"stream_answer", "StreamState", "stream_frame"},
            {
                "FAILURE_UNAVAILABLE": "unavailable",
                "json": json,
                "HumanMessage": lambda **kw: SimpleNamespace(**kw),
                "to_chat_response": lambda answer, id: SimpleNamespace(
                    answer=answer, model_dump=lambda **kw: {"answer": answer}
                ),
            },
        )

        class Graph:
            def __init__(self, mode):
                self.mode = mode

            def stream(self, *args, **kwargs):
                yield "custom", "Synthetic"
                if self.mode == "error":
                    raise Failure("private detail")
                yield (
                    "updates",
                    {
                        "knowledge_agent": {
                            "messages": [
                                SimpleNamespace(
                                    content="Other"
                                    if self.mode == "mismatch"
                                    else "Synthetic"
                                )
                            ],
                            "failure": None,
                        }
                    },
                )

        body = SimpleNamespace(message="Synthetic question", conversation_id=None)
        for mode in ["success", "error", "mismatch"]:
            frames = [json.loads(s) for s in ns["stream_answer"](Graph(mode), body, {})]
            self.assertEqual(
                frames[-1]["type"], "complete" if mode == "success" else "error"
            )
            self.assertNotIn("private detail", str(frames))


if __name__ == "__main__":
    unittest.main()
