"""Tests for AGENT_STRUCTURED_BLOCKS in the chat, streaming and history routes, with fake graphs
and stores.
"""

import json

from fake_checkpointer import FakeCheckpointer
from fake_conversations import FakeConversationStore
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.agents.orchestrator.constants import (
    FAILURE_INSUFFICIENT_KNOWLEDGE,
    INSUFFICIENT_KNOWLEDGE_REPLY,
)
from app.api.config import AgentAPISettings, load_api_settings
from app.api.conversations import CONVERSATIONS_PATH
from app.api.main import CHAT_PATH, create_app
from app.api.streaming import STREAM_MEDIA
from app.conversations.service import ConversationService

TEST_TOKEN = "synthetic-service-token-0123456789abcdef"
CITIZEN = "11111111-2222-4333-8444-555555555555"
AUTH = {"Authorization": f"Bearer {TEST_TOKEN}", "X-GovAI-Citizen": CITIZEN}
STRUCTURED_ANSWER = (
    "Follow these steps:\n1. Fill test form TF-1.\n2. Hand it in at the test counter."
)
PLAIN_ANSWER = "A single synthetic paragraph."


# Fakes


class FakeGraph:
    def __init__(self, answer, failure=None):

        self.answer = answer
        self.failure = failure

    def invoke(self, state, config=None, **kwargs):

        result = {
            "messages": [AIMessage(content=self.answer)],
            "reply": AIMessage(content=self.answer),
            "failure": self.failure,
        }

        return result

    async def astream(self, state, config, stream_mode):

        yield "custom", self.answer
        yield (
            "updates",
            {
                "knowledge_agent": {
                    "messages": [AIMessage(content=self.answer)],
                    "failure": self.failure,
                }
            },
        )


# Helper functions


def make_client(graph, structured, conversations=None, memory_graph=None):

    settings = AgentAPISettings(
        auth_mode="bearer", token=TEST_TOKEN, structured_blocks=structured
    )
    app = create_app(
        graph=graph,
        settings=settings,
        memory_graph=memory_graph,
        conversations=conversations,
    )
    client = TestClient(app)

    return client


def saved_conversation(conversations, answer):

    started = conversations.start(CITIZEN, None, "Synthetic question?")
    conversations.complete(started, answer)

    return started.conversation_id


# Settings


def test_flag_is_off_by_default_and_read_from_env():

    base = {"AGENT_API_AUTH_MODE": "bearer", "AGENT_API_TOKEN": TEST_TOKEN}

    assert load_api_settings(environ=base).structured_blocks is False
    assert (
        load_api_settings(
            environ={**base, "AGENT_STRUCTURED_BLOCKS": "true"}
        ).structured_blocks
        is True
    )
    assert (
        load_api_settings(
            environ={**base, "AGENT_STRUCTURED_BLOCKS": "false"}
        ).structured_blocks
        is False
    )


# Chat


def test_flag_off_sends_no_blocks():

    with make_client(FakeGraph(STRUCTURED_ANSWER), structured=False) as client:
        body = client.post(
            CHAT_PATH, json={"message": "Synthetic question"}, headers=AUTH
        ).json()

    assert body == {"answer": STRUCTURED_ANSWER}


def test_flag_on_adds_blocks_next_to_the_full_answer():

    with make_client(FakeGraph(STRUCTURED_ANSWER), structured=True) as client:
        body = client.post(
            CHAT_PATH, json={"message": "Synthetic question"}, headers=AUTH
        ).json()

    assert body["answer"] == STRUCTURED_ANSWER
    assert body["blocks_version"] == 1
    assert body["blocks"] == [
        {
            "type": "steps",
            "title": "Follow these steps",
            "items": [
                {"text": "Fill test form TF-1."},
                {"text": "Hand it in at the test counter."},
            ],
        }
    ]


def test_flag_on_plain_answer_has_no_blocks():

    with make_client(FakeGraph(PLAIN_ANSWER), structured=True) as client:
        body = client.post(
            CHAT_PATH, json={"message": "Synthetic question"}, headers=AUTH
        ).json()

    assert body == {"answer": PLAIN_ANSWER}


def test_flag_on_failure_reply_is_a_notice():

    graph = FakeGraph(
        INSUFFICIENT_KNOWLEDGE_REPLY, failure=FAILURE_INSUFFICIENT_KNOWLEDGE
    )
    with make_client(graph, structured=True) as client:
        body = client.post(
            CHAT_PATH, json={"message": "Synthetic question"}, headers=AUTH
        ).json()

    assert body["blocks"] == [
        {"type": "notice", "level": "important", "text": INSUFFICIENT_KNOWLEDGE_REPLY}
    ]


def test_flag_on_conversation_reply_and_replay_have_blocks():

    conversations = ConversationService(
        FakeConversationStore(), FakeCheckpointer(), 6, 90, 600
    )
    graph = FakeGraph(STRUCTURED_ANSWER)
    with make_client(
        graph, structured=True, conversations=conversations, memory_graph=graph
    ) as client:
        first = client.post(
            CHAT_PATH, json={"message": "Synthetic question"}, headers=AUTH
        ).json()
        replay = client.post(
            CHAT_PATH,
            json={
                "message": "Synthetic question",
                "conversation_id": first["conversation_id"],
            },
            headers=AUTH,
        ).json()

    assert first["blocks"][0]["type"] == "steps"
    assert replay["answer"] == STRUCTURED_ANSWER
    assert replay["blocks"] == first["blocks"]


# Streaming


def test_stream_sends_blocks_only_in_the_complete_frame():

    with make_client(FakeGraph(STRUCTURED_ANSWER), structured=True) as client:
        result = client.post(
            CHAT_PATH,
            json={"message": "Synthetic question"},
            headers={**AUTH, "Accept": STREAM_MEDIA},
        )

    frames = []
    for line in result.text.splitlines():
        frames.append(json.loads(line))

    assert [frame["type"] for frame in frames] == ["text", "complete"]
    assert set(frames[0]) == {"v", "type", "text"}
    assert frames[1]["reply"]["blocks"][0]["type"] == "steps"
    assert frames[1]["reply"]["answer"] == STRUCTURED_ANSWER


def test_stream_flag_off_has_no_blocks():

    with make_client(FakeGraph(STRUCTURED_ANSWER), structured=False) as client:
        result = client.post(
            CHAT_PATH,
            json={"message": "Synthetic question"},
            headers={**AUTH, "Accept": STREAM_MEDIA},
        )

    assert json.loads(result.text.splitlines()[-1])["reply"] == {
        "answer": STRUCTURED_ANSWER
    }


# History


def test_saved_turns_get_blocks_again_when_the_flag_is_on():

    conversations = ConversationService(
        FakeConversationStore(), FakeCheckpointer(), 6, 90, 600
    )
    structured_id = saved_conversation(conversations, STRUCTURED_ANSWER)
    plain_id = saved_conversation(conversations, PLAIN_ANSWER)

    with make_client(
        FakeGraph(PLAIN_ANSWER), structured=True, conversations=conversations
    ) as client:
        structured = client.get(
            f"{CONVERSATIONS_PATH}/{structured_id}/turns", headers=AUTH
        ).json()
        plain = client.get(
            f"{CONVERSATIONS_PATH}/{plain_id}/turns", headers=AUTH
        ).json()

    assert structured["turns"][0]["answer"] == STRUCTURED_ANSWER
    assert structured["turns"][0]["blocks_version"] == 1
    assert structured["turns"][0]["blocks"][0]["type"] == "steps"
    assert "blocks" not in plain["turns"][0]


def test_saved_turns_have_no_block_fields_when_the_flag_is_off():

    conversations = ConversationService(
        FakeConversationStore(), FakeCheckpointer(), 6, 90, 600
    )
    conversation_id = saved_conversation(conversations, STRUCTURED_ANSWER)

    with make_client(
        FakeGraph(PLAIN_ANSWER), structured=False, conversations=conversations
    ) as client:
        body = client.get(
            f"{CONVERSATIONS_PATH}/{conversation_id}/turns", headers=AUTH
        ).json()

    turn = body["turns"][0]
    assert "blocks" not in turn
    assert "blocks_version" not in turn
    assert body["next_before"] is None
