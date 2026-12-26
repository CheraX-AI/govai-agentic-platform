"""Tests for app/deadline.py and how the LLM, the search and the Knowledge Agent keep to it; no
real service is called.
"""

import socket
import threading
import time

import httpx
import pytest
from helpers import SYNTHETIC_SOURCE, make_settings
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import Field

from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.deadline import (
    DEFAULT_BUDGET_SECONDS,
    MIN_BUDGET_SECONDS,
    Deadline,
    budget_seconds,
    deadline_from,
    unlimited,
)
from app.llm.exceptions import LLMTimeoutError, LLMUnavailableError
from app.llm.provider import LLMProvider, invoke_llm, invoke_llm_in_time
from app.tools.knowledge_rag_client import (
    KnowledgeRagClient,
    KnowledgeServiceUnavailableError,
    RagClientSettings,
)

MESSAGES = [HumanMessage(content="Synthetic test question")]


# Fakes


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self):

        self.now = 100.0

    def __call__(self):

        return self.now


class ScriptedChatModel(FakeListChatModel):
    """Raises the queued errors in turn, then answers; records the timeout of each call."""

    errors: list = Field(default_factory=list)
    timeouts: list = Field(default_factory=list)

    def invoke(self, messages, config=None, **kwargs):

        self.timeouts.append(kwargs.get("timeout"))
        if self.errors:
            raise self.errors.pop(0)

        return super().invoke(messages, config=config, **kwargs)


def scripted_provider(errors=(), timeout_seconds=15):

    # A provider whose model fails as scripted; the settings give its own timeout

    chat_model = ScriptedChatModel(
        responses=["Synthetic answer."], errors=list(errors), timeouts=[]
    )
    settings = make_settings().model_copy(update={"timeout_seconds": timeout_seconds})
    provider = LLMProvider(chat_model=chat_model, settings=settings)

    return provider


def silent_server():

    # A TCP server that accepts connections and never answers, like a hung LLM endpoint

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    accepted = []

    def accept_all():
        while True:
            try:
                accepted.append(server.accept())
            except OSError:
                return

    threading.Thread(target=accept_all, daemon=True).start()

    return server


# Deadline


def test_remaining_time_counts_down_and_never_goes_below_zero():

    clock = FakeClock()
    deadline = Deadline(10, clock=clock)

    clock.now += 4
    assert deadline.remaining() == 6
    assert deadline.allows(6)
    assert not deadline.allows(7)

    clock.now += 20
    assert deadline.remaining() == 0


def test_step_timeout_keeps_the_reserve_and_its_own_limit():

    clock = FakeClock()
    deadline = Deadline(10, clock=clock)

    assert deadline.timeout(4, reserve=2) == 4
    assert deadline.timeout(30, reserve=2) == 8

    clock.now += 9
    assert deadline.timeout(4, reserve=2) == 0


def test_steps_are_timed_in_milliseconds_even_when_they_fail():

    clock = FakeClock()
    deadline = Deadline(10, clock=clock)

    with pytest.raises(RuntimeError), deadline.step("search"):
        clock.now += 1.25
        raise RuntimeError("synthetic failure")

    assert deadline.timings == {"search": 1250}
    assert deadline.total_ms() == 1250


def test_a_run_without_a_deadline_is_unlimited():

    deadline = deadline_from({"configurable": {"thread_id": "c1"}})

    assert deadline.allows(10**6)
    assert deadline.timeout(4, reserve=2) == 4
    assert unlimited().remaining() > 10**6


@pytest.mark.parametrize(
    "header, expected",
    [
        (None, DEFAULT_BUDGET_SECONDS),
        ("", DEFAULT_BUDGET_SECONDS),
        ("abc", DEFAULT_BUDGET_SECONDS),
        ("-5000", DEFAULT_BUDGET_SECONDS),
        ("12000", 12),
        ("90000", DEFAULT_BUDGET_SECONDS),
        ("10", MIN_BUDGET_SECONDS),
    ],
)
def test_the_callers_budget_can_only_shorten_the_agents(header, expected):

    assert budget_seconds(header, DEFAULT_BUDGET_SECONDS) == expected


# The LLM keeps to the deadline


def test_one_call_uses_the_given_timeout():

    provider = scripted_provider()

    invoke_llm(provider, MESSAGES, timeout=3.5)

    assert provider.chat_model.timeouts == [3.5]


def test_no_time_left_fails_without_calling_the_model():

    provider = scripted_provider()

    with pytest.raises(LLMTimeoutError):
        invoke_llm(provider, MESSAGES, timeout=0)

    assert provider.chat_model.timeouts == []


def test_unavailable_model_is_retried_once_when_time_is_left(monkeypatch):

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    provider = scripted_provider(errors=[LLMUnavailableError("synthetic 503")])

    answer = invoke_llm_in_time(provider, MESSAGES, lambda: 20)

    assert answer == "Synthetic answer."
    assert provider.chat_model.timeouts == [15, 15]


def test_no_retry_when_too_little_time_is_left(monkeypatch):

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    provider = scripted_provider(errors=[LLMUnavailableError("synthetic 503")])

    with pytest.raises(LLMUnavailableError):
        invoke_llm_in_time(provider, MESSAGES, lambda: 4)

    assert provider.chat_model.timeouts == [4]


def test_timeout_is_never_retried(monkeypatch):

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    provider = scripted_provider(errors=[LLMTimeoutError("synthetic timeout")])

    with pytest.raises(LLMTimeoutError):
        invoke_llm_in_time(provider, MESSAGES, lambda: 20)

    assert len(provider.chat_model.timeouts) == 1


def test_second_failure_is_raised(monkeypatch):

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    provider = scripted_provider(
        errors=[LLMUnavailableError("first"), LLMUnavailableError("second")]
    )

    with pytest.raises(LLMUnavailableError):
        invoke_llm_in_time(provider, MESSAGES, lambda: 20)

    assert len(provider.chat_model.timeouts) == 2


def test_hung_model_is_cut_off_at_the_deadline_not_its_own_timeout():

    # A real OpenAI-compatible client with a 30 second timeout, against a server that never answers

    server = silent_server()
    try:
        chat_model = ChatOpenAI(
            model="synthetic",
            base_url=f"http://127.0.0.1:{server.getsockname()[1]}/v1",
            api_key="synthetic-key",
            timeout=30,
            max_retries=0,
        )
        provider = LLMProvider(
            chat_model=chat_model,
            settings=make_settings().model_copy(update={"timeout_seconds": 30}),
        )
        deadline = Deadline(1.5)
        started = time.monotonic()

        with pytest.raises(LLMTimeoutError):
            invoke_llm_in_time(provider, MESSAGES, deadline.remaining)

        elapsed = time.monotonic() - started
    finally:
        server.close()

    assert elapsed < 5


# The search keeps to the deadline


def rag_client(handler, timeout_seconds=10):

    # The real client over a fake transport that records each request's timeout

    settings = RagClientSettings(
        KNOWLEDGE_SERVICE_URL="http://knowledge.test",
        KNOWLEDGE_TOP_K=3,
        KNOWLEDGE_TIMEOUT_SECONDS=timeout_seconds,
    )
    http_client = httpx.Client(
        base_url="http://knowledge.test", transport=httpx.MockTransport(handler)
    )
    client = KnowledgeRagClient(settings, http_client=http_client)

    return client


def test_search_waits_no_longer_than_the_time_left():

    timeouts = []

    def handler(request):
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"results": []})

    client = rag_client(handler)
    client.retrieve("Synthetic question?", time_left=3)
    client.retrieve("Synthetic question?", time_left=60)

    assert timeouts == [3, 10]


def test_search_with_no_time_left_is_not_sent():

    def handler(request):
        raise AssertionError("the search must not be sent")

    with pytest.raises(KnowledgeServiceUnavailableError):
        rag_client(handler).retrieve("Synthetic question?", time_left=0)


# The Knowledge Agent shares the time between the search and the answer


class RecordingRagClient:
    """Records the search budget and returns synthetic evidence for generation."""

    def __init__(self):

        self.time_left = []

    def retrieve(
        self, question, department_id=None, service_id=None, request_id=None, time_left=None
    ):

        self.time_left.append(time_left)

        return [SYNTHETIC_SOURCE]


def test_search_leaves_time_for_the_answer_and_both_are_timed():

    clock = FakeClock()
    rag = RecordingRagClient()
    provider = scripted_provider()
    agent = KnowledgeAgent(provider=provider, rag_client=rag)
    deadline = Deadline(20, clock=clock)

    agent.answer("Synthetic question?", deadline=deadline)

    # 20 seconds: the search may use 12, keeping 6 for the answer and 2 for saving; the answer may
    # use 15 (its own limit)

    assert rag.time_left == [12]
    assert provider.chat_model.timeouts == [15]
    assert set(deadline.timings) == {"search", "answer"}
