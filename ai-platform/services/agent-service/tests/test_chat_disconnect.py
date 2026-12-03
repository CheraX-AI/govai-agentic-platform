"""Tests that an answer is saved when core-service stops waiting, on a real uvicorn server with a blocking fake agent."""

import socket
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
import uvicorn

from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.api.main import CHAT_PATH
from test_api import AUTH, CONVERSATION_ID, MESSAGE_ID, MemorySetup

QUESTION = "What do I hand in at the test passport counter?"
BODY = {"message": QUESTION, "conversation_id": CONVERSATION_ID, "message_id": MESSAGE_ID}

# Generous bounds, so a slow machine does not fail the tests
WAIT_SECONDS = 5

# Short enough that the caller gives up while the agent is still blocked
CALLER_TIMEOUT_SECONDS = 0.3


# Fakes

class BlockingKnowledgeAgent:
    """Answers only once released, and counts its calls."""

    def __init__(self):

        self.entered = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.calls = 0

    def answer(self, question, request_id=None, history=(), context=None, deadline=None, search_query=None):

        with self.lock:
            self.calls += 1
        self.entered.set()

        # Wait for the test, never longer than the bound
        self.release.wait(WAIT_SECONDS)
        answer = KnowledgeAnswer(answer=f"Answer to: {question}", scope="govai_documents", prompt_version="v2")

        return answer


# Helpers

@contextmanager
def running(app):
    """Serve the app on a free local port in a daemon thread; yields its base URL and always stops it."""

    # Bind port 0 first, so the port is known before the server starts
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()

    try:
        # Wait until it accepts requests
        deadline = time.monotonic() + WAIT_SECONDS
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("the test server did not start")
            time.sleep(0.01)

        yield f"http://127.0.0.1:{port}"

    finally:
        server.should_exit = True
        thread.join(WAIT_SECONDS)
        sock.close()


def post(base_url, timeout=WAIT_SECONDS):

    response = httpx.post(f"{base_url}{CHAT_PATH}", json=BODY, headers=AUTH, timeout=timeout)

    return response


def disconnect(base_url):

    # The caller gives up while the agent is still answering, as core-service does after its timeout
    with pytest.raises(httpx.ReadTimeout):
        post(base_url, timeout=CALLER_TIMEOUT_SECONDS)


def wait_until_saved(store):

    # The turn is completed by the request's own thread, after the caller has gone
    deadline = time.monotonic() + WAIT_SECONDS
    while store.statuses(CONVERSATION_ID) != ["completed"]:
        if time.monotonic() > deadline:
            raise AssertionError(f"the answer was not saved: {store.statuses(CONVERSATION_ID)}")
        time.sleep(0.02)


@pytest.fixture
def setup():

    created = MemorySetup(agent=BlockingKnowledgeAgent())

    yield created

    # Never leave a request thread blocked
    created.agent.release.set()


# Tests

def test_answer_is_saved_when_the_caller_disconnects(setup):

    with running(setup.app) as base_url:
        disconnect(base_url)
        setup.agent.release.set()
        wait_until_saved(setup.store)

    rows = [row for row in setup.store.turn_rows if row["conversation_id"] == CONVERSATION_ID]
    assert rows[0]["answer"] == f"Answer to: {QUESTION}"
    assert rows[0]["message_id"] == MESSAGE_ID


def test_resend_after_a_disconnect_replays_without_a_second_model_call(setup):

    with running(setup.app) as base_url:
        disconnect(base_url)
        setup.agent.release.set()
        wait_until_saved(setup.store)

        resent = post(base_url)

    assert resent.status_code == 200
    assert resent.json() == {"answer": f"Answer to: {QUESTION}", "conversation_id": CONVERSATION_ID}
    assert setup.agent.calls == 1


def test_resend_while_the_answer_is_still_running_gets_409_with_retry_after(setup):

    with running(setup.app) as base_url:
        disconnect(base_url)
        assert setup.agent.entered.wait(WAIT_SECONDS)

        # The first run still holds the turn, so the resend is told to wait, not run again
        busy = post(base_url)

        setup.agent.release.set()
        wait_until_saved(setup.store)
        replayed = post(base_url)

    assert busy.status_code == 409
    assert busy.headers["Retry-After"] == "2"
    assert replayed.status_code == 200
    assert replayed.json()["answer"] == f"Answer to: {QUESTION}"
    assert setup.agent.calls == 1
