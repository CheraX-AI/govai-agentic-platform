"""The Knowledge Agent: retrieves documents, asks the LLM, and returns an answer that does not name its sources."""

import logging
import re
from pathlib import Path

from app.agents.knowledge_agent.prompts import (
    AVAILABLE_DOCUMENTS_SCOPE,
    PROMPT_VERSION,
    build_rag_messages,
    build_trace_config,
)
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.knowledge_agent.validation import MIN_SEARCH_LENGTH, clean_question
from app.llm.exceptions import LLMError
from app.llm.provider import invoke_llm, load_llm_provider, stream_llm, astream_llm
from app.tools.knowledge_rag_client import create_rag_client

logger = logging.getLogger(__name__)

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# A document number the model may still write, e.g. [2] or [1, 3], with the space before it
CITATION_PATTERN = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")


def stable_partial_text(raw):
    """Buffer a trailing unfinished citation in linear time."""
    index = len(raw) - 1
    while index >= 0 and (raw[index].isdecimal() or raw[index] == "," or raw[index].isspace()):
        index -= 1
    return raw[:index].rstrip() if index >= 0 and raw[index] == "[" else raw


# Agent

class KnowledgeAgent:
    """Answers questions from the documents the knowledge service returns."""

    def __init__(self, provider, rag_client, service_scope=AVAILABLE_DOCUMENTS_SCOPE):

        self.provider = provider
        self.rag_client = rag_client
        self.service_scope = service_scope

    def answer(self, question, request_id=None, history=(), on_text=None):
        """Answer one question; history is the earlier conversation, oldest first.

        Raises InvalidQuestionError for an empty or too long question
        (before any service is called), a KnowledgeServiceError when the
        documents cannot be retrieved, and an LLMError when the model fails.
        """

        question = clean_question(question)

        # A message like "hi" or "ok" is too short to search, so the model answers it without documents
        sources = []
        if len(question) >= MIN_SEARCH_LENGTH:

            # Find the matching chunks, limited to the scope's department and service if it has them
            sources = self.rag_client.retrieve(
                question,
                department_id=self.service_scope.department_id,
                service_id=self.service_scope.service_id,
                request_id=request_id,
            )

        # Build the messages and ask the model, labelled for LangSmith
        messages = build_rag_messages(question, sources, history)
        if on_text is None:
            answer_text = invoke_llm(self.provider, messages, config=build_trace_config(self.service_scope))
        else:
            published = ""

            def publish(raw):
                nonlocal published
                # Buffer unfinished document numbers, including whitespace before them.
                # Reuse the existing final citation policy; do not expose raw model tokens.
                stable = stable_partial_text(raw)
                cleaned = remove_citations(stable)
                if not cleaned.startswith(published):
                    raise LLMError("Unstable partial answer")
                delta = cleaned[len(published):]
                if delta and (not published or len(delta.encode("utf-8")) >= 64):
                    on_text(delta)
                    published = cleaned

            answer_text = stream_llm(self.provider, messages, publish, config=build_trace_config(self.service_scope))
            final = remove_citations(answer_text)
            if not final.startswith(published):
                raise LLMError("Unstable final answer")
            if final[len(published):]:
                on_text(final[len(published):])


        # Citizens are not shown where the answer came from, so drop any document numbers
        answer_text = remove_citations(answer_text)
        if not answer_text:
            raise LLMError("The model returned only document numbers")

        answer = self.build_answer(answer_text)
        self.log_answer(request_id, retrieved=len(sources))

        return answer

    async def aanswer(self, question, request_id=None, history=(), on_text=None):
        """Async streaming counterpart; same retrieval scope, prompts and citation policy."""
        question = clean_question(question)
        sources = []
        if len(question) >= MIN_SEARCH_LENGTH:
            sources = await self.rag_client.aretrieve(
                question, department_id=self.service_scope.department_id,
                service_id=self.service_scope.service_id, request_id=request_id,
            )
        messages = build_rag_messages(question, sources, history)
        published = ""

        def publish(raw):
            nonlocal published
            stable = stable_partial_text(raw)
            cleaned = remove_citations(stable)
            if not cleaned.startswith(published):
                raise LLMError("Unstable partial answer")
            delta = cleaned[len(published):]
            if delta and (not published or len(delta.encode("utf-8")) >= 64):
                if on_text:
                    on_text(delta)
                published = cleaned

        raw = await astream_llm(self.provider, messages, publish, config=build_trace_config(self.service_scope))
        answer_text = remove_citations(raw)
        if not answer_text or not answer_text.startswith(published):
            raise LLMError("Invalid completed answer")
        if on_text and answer_text[len(published):]:
            on_text(answer_text[len(published):])
        self.log_answer(request_id, retrieved=len(sources))
        return self.build_answer(answer_text)

    # Helper methods

    def build_answer(self, answer_text):

        # The answer with the scope and prompt version that produced it
        answer = KnowledgeAnswer(
            answer=answer_text,
            scope=self.service_scope.scope_id,
            prompt_version=PROMPT_VERSION,
        )

        return answer

    def log_answer(self, request_id, retrieved):

        # Log the outcome without the question or answer text
        logger.info(
            "knowledge answer generated",
            extra={
                "request_id": request_id,
                "scope": self.service_scope.scope_id,
                "retrieved": retrieved,
            },
        )


# Public functions

def create_knowledge_agent(env_file=ENV_FILE):
    """Build the Knowledge Agent with the RAG client and the Azure OpenAI LLM from .env."""

    # The RAG client first: it needs no connection to be created
    rag_client = create_rag_client(env_file=env_file)

    # The Azure OpenAI chat model
    provider = load_llm_provider(env_file=env_file)

    agent = KnowledgeAgent(provider=provider, rag_client=rag_client)

    return agent


def remove_citations(answer_text):
    """Remove document numbers such as [1] or [1, 3] from the answer text."""

    # Drop each marker with the space before it, so no gap is left before punctuation
    cleaned = CITATION_PATTERN.sub("", answer_text).strip()

    return cleaned
