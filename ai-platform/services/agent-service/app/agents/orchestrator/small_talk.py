"""The small-talk reply: greetings, questions about GovAI, and polite redirects of unrelated
requests.
"""

import logging

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.agents.orchestrator.prompts import SMALL_TALK_PROMPT, SMALL_TALK_PROMPT_VERSION
from app.llm.provider import invoke_llm
from app.llm.tracing import build_trace_config
from app.memory.window import recent_history

logger = logging.getLogger(__name__)

AGENT_NAME = "small_talk"


# Models


class SmallTalkAnswer(BaseModel):
    """A small-talk reply and the prompt version that produced it."""

    answer: str
    prompt_version: str


# Responder


class SmallTalkResponder:
    """Replies to small talk with the same answer() contract as the agents, so AgentNode can run
    it.
    """

    def __init__(self, provider):

        self.provider = provider

    def answer(self, question, request_id=None, history=()):
        """Reply to one message; raises an LLMError when the model fails."""

        # The persona prompt, the recent chat, then the message

        messages = [SystemMessage(content=SMALL_TALK_PROMPT)]
        messages.extend(recent_history(history))
        messages.append(HumanMessage(content=question))

        config = build_trace_config(AGENT_NAME, "answer", SMALL_TALK_PROMPT_VERSION)
        answer_text = invoke_llm(self.provider, messages, config=config)

        # Log the outcome without the message or reply text

        logger.info("small talk answered", extra={"request_id": request_id})

        answer = SmallTalkAnswer(
            answer=answer_text, prompt_version=SMALL_TALK_PROMPT_VERSION
        )

        return answer
