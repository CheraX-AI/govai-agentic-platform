"""Measure chat API latency (p50, p95, p99) against a simulated search and LLM, so no service or
token is used.

Usage (from the agent-service folder):

    python scripts/measure_latency.py --requests 200 --llm-seconds 1.5 --slow-share 0.1
--slow-seconds 40

The real API, deadline and Knowledge Agent run; only the knowledge service and Azure
OpenAI are replaced by fakes that wait. A share of the LLM calls can hang (slow-share),
to show that every reply still arrives before the deadline. Memory is off.
"""

import argparse
import random
import statistics
import sys
import time
from pathlib import Path

# Running "python scripts/measure_latency.py" puts only scripts/ on the path, so add agent-service/

SERVICE_ROOT = Path(__file__).resolve().parent.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.agents.orchestrator.workflow import build_graph
from app.api.config import AgentAPISettings
from app.api.main import CHAT_PATH, create_app
from app.llm.config import LLMSettings
from app.llm.exceptions import LLMTimeoutError
from app.llm.provider import LLMProvider

TOKEN = "synthetic-latency-token-0123456789abcdef"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "X-GovAI-Citizen": "synthetic-citizen"}


# Fakes


class WaitingRagClient:
    """Waits like the knowledge service, never past the time it was given, and finds nothing."""

    def __init__(self, seconds):

        self.seconds = seconds

    def retrieve(
        self,
        question,
        department_id=None,
        service_id=None,
        request_id=None,
        time_left=None,
    ):

        time.sleep(
            min(
                self.seconds,
                max(0.0, time_left if time_left is not None else self.seconds),
            )
        )

        return []


class WaitingChatModel(FakeListChatModel):
    """Waits like Azure OpenAI; a share of calls hang until their timeout runs out."""

    seconds: float = 1.0
    slow_share: float = 0.0
    slow_seconds: float = 40.0

    def invoke(self, messages, config=None, **kwargs):

        # A hung call ends only when its timeout does, like a real client

        timeout = kwargs.get("timeout") or self.slow_seconds
        wait = self.slow_seconds if random.random() < self.slow_share else self.seconds
        if wait >= timeout:
            time.sleep(timeout)
            raise LLMTimeoutError("Simulated timeout")

        time.sleep(wait)

        return super().invoke(messages, config=config)


# Public functions


def main():

    args = read_args()
    random.seed(args.seed)

    # The real API around the real Knowledge Agent, with the simulated services

    client = TestClient(
        create_app(
            graph=build_graph(simulated_agent(args)), settings=api_settings(args)
        )
    )
    durations = []
    failures = 0

    with client:
        for number in range(args.requests):
            started = time.monotonic()
            response = client.post(
                CHAT_PATH,
                json={"message": f"Synthetic question {number}?"},
                headers=HEADERS,
            )
            durations.append(time.monotonic() - started)
            if response.status_code != 200:
                failures += 1

    print_report(durations, failures, args)

    return 0


# Helper functions


def read_args():

    parser = argparse.ArgumentParser(
        description="Chat API latency against simulated services"
    )
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--search-seconds", type=float, default=1.0)
    parser.add_argument("--llm-seconds", type=float, default=1.5)
    parser.add_argument(
        "--slow-share", type=float, default=0.0, help="share of LLM calls that hang"
    )
    parser.add_argument("--slow-seconds", type=float, default=40.0)
    parser.add_argument("--deadline-seconds", type=float, default=25.0)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    return args


def simulated_agent(args):

    # Settings like .env, with the simulated chat model

    settings = LLMSettings(
        AZURE_OPENAI_ENDPOINT="https://synthetic.openai.azure.com/openai/v1",
        AZURE_OPENAI_API_KEY="synthetic-key",
        LLM_MODEL="synthetic",
        LLM_TEMPERATURE=0.1,
        LLM_MAX_TOKENS=512,
        LLM_TIMEOUT_SECONDS=15,
    )
    chat_model = WaitingChatModel(
        responses=["Synthetic answer."],
        seconds=args.llm_seconds,
        slow_share=args.slow_share,
        slow_seconds=args.slow_seconds,
    )
    agent = KnowledgeAgent(
        provider=LLMProvider(chat_model=chat_model, settings=settings),
        rag_client=WaitingRagClient(args.search_seconds),
    )

    return agent


def api_settings(args):

    settings = AgentAPISettings(
        auth_mode="bearer", token=TOKEN, request_deadline_seconds=args.deadline_seconds
    )

    return settings


def print_report(durations, failures, args):

    # Percentiles of the whole request, as core-service sees it

    cuts = statistics.quantiles(durations, n=100, method="inclusive")
    print(
        f"requests {len(durations)}, not answered {failures}, deadline {args.deadline_seconds}s"
    )
    print(
        f"p50 {cuts[49]:.2f}s  p95 {cuts[94]:.2f}s  p99 {cuts[98]:.2f}s  max {max(durations):.2f}s"
    )


if __name__ == "__main__":
    sys.exit(main())
