"""Tests for app/agents/orchestrator/router.py and small_talk.py with a fake chat model."""

import pytest
from helpers import make_settings
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import Field

from app.agents.orchestrator.constants import ROUTE_KNOWLEDGE, ROUTE_SMALL_TALK
from app.agents.orchestrator.prompts import (
    ROUTE_DESCRIPTIONS,
    SMALL_TALK_PROMPT,
    SMALL_TALK_PROMPT_VERSION,
    build_router_prompt,
)
from app.agents.orchestrator.router import Router, build_router_messages
from app.agents.orchestrator.small_talk import SmallTalkResponder
from app.llm.exceptions import LLMError
from app.llm.provider import LLMProvider

HISTORY = [
    HumanMessage(content="How do I register for a TIN?"),
    AIMessage(content="Online or in person?"),
]


# Fakes


class RecordingChatModel(FakeListChatModel):
    """A fake chat model that keeps the messages of each call, or times out when told to."""

    received: list = Field(default_factory=list)
    fail: bool = False

    def invoke(self, messages, config=None, **kwargs):

        self.received.append(messages)
        if self.fail:
            raise TimeoutError("synthetic timeout")

        return super().invoke(messages, config=config, **kwargs)


def make_provider(replies=("knowledge",), fail=False):

    chat_model = RecordingChatModel(responses=list(replies), received=[], fail=fail)
    provider = LLMProvider(chat_model=chat_model, settings=make_settings())

    return provider


def route(reply, fail=False):

    # Route one synthetic message with the model giving the reply

    router = Router(make_provider([reply], fail=fail), ROUTE_DESCRIPTIONS)
    chosen = router.route("Hello!")

    return chosen


# Routing


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("knowledge", ROUTE_KNOWLEDGE),
        ("small_talk", ROUTE_SMALL_TALK),
        ("Small talk.", ROUTE_SMALL_TALK),
        ("SMALL-TALK", ROUTE_SMALL_TALK),
        (" Knowledge\n", ROUTE_KNOWLEDGE),
    ],
)
def test_reply_is_read_as_a_route(reply, expected):

    assert route(reply) == expected


@pytest.mark.parametrize("reply", ["booking", "I think this is small talk", "???"])
def test_unknown_reply_falls_back_to_knowledge(reply):

    assert route(reply) == ROUTE_KNOWLEDGE


def test_model_failure_falls_back_to_knowledge():

    assert route("small_talk", fail=True) == ROUTE_KNOWLEDGE


def test_router_sees_the_chat_and_the_latest_message():

    messages = build_router_messages("Online", HISTORY, ROUTE_DESCRIPTIONS)

    assert isinstance(messages[0], SystemMessage)
    assert messages[1].content == (
        "Conversation so far:\n"
        "Citizen: How do I register for a TIN?\n"
        "Assistant: Online or in person?\n\n"
        "Latest message:\nOnline"
    )


def test_router_sees_only_the_last_six_messages():

    history = [HumanMessage(content=f"Question {number}?") for number in range(10)]

    messages = build_router_messages("Next?", history, ROUTE_DESCRIPTIONS)

    assert "Question 3?" not in messages[1].content
    assert "Question 4?" in messages[1].content


def test_router_prompt_lists_every_route():

    prompt = build_router_prompt(ROUTE_DESCRIPTIONS)

    for name, description in ROUTE_DESCRIPTIONS.items():
        assert f"- {name}: {description}" in prompt
    assert "When unsure, choose knowledge." in prompt


# Small talk


def test_small_talk_reply_uses_the_persona_prompt_and_the_chat():

    provider = make_provider(["Hello! How can I help?"])

    answer = SmallTalkResponder(provider).answer("Hi", history=HISTORY)

    messages = provider.chat_model.received[0]
    assert answer.answer == "Hello! How can I help?"
    assert answer.prompt_version == SMALL_TALK_PROMPT_VERSION
    assert messages[0].content == SMALL_TALK_PROMPT
    assert [message.content for message in messages[1:]] == [
        "How do I register for a TIN?",
        "Online or in person?",
        "Hi",
    ]


def test_small_talk_model_failure_is_an_llm_error():

    with pytest.raises(LLMError):
        SmallTalkResponder(make_provider(fail=True)).answer("Hi")


@pytest.mark.parametrize(
    "rule",
    [
        "greetings",
        "never state facts about government services",
        "cannot register users",
        "prepare a draft",
    ],
)
def test_small_talk_prompt_keeps_its_rules(rule):

    prompt = " ".join(SMALL_TALK_PROMPT.split()).lower()

    assert rule in prompt
