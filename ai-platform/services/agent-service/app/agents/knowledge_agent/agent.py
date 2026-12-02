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
from app.agents.knowledge_agent.validation import MAX_QUESTION_LENGTH, MIN_SEARCH_LENGTH, clean_question
from app.context.models import MAX_SEARCH_QUERY_LENGTH, load_context, redact_text
from app.deadline import unlimited
from app.llm.exceptions import LLMError
from app.llm.provider import invoke_llm_in_time, load_llm_provider
from app.tools.knowledge_rag_client import create_rag_client

logger = logging.getLogger(__name__)

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# A document number the model may still write, e.g. [2] or [1, 3], with the space before it
CITATION_PATTERN = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")

# Seconds kept back after the answer for saving it and replying
SAVE_RESERVE_SECONDS = 2

# The search never takes the time the answer needs
ANSWER_MIN_SECONDS = 6


# Agent

class KnowledgeAgent:
    """Answers questions from the documents the knowledge service returns."""

    def __init__(self, provider, rag_client, service_scope=AVAILABLE_DOCUMENTS_SCOPE):

        self.provider = provider
        self.rag_client = rag_client
        self.service_scope = service_scope

    def answer(self, question, request_id=None, history=(), context=None, deadline=None, search_query=None):
        """Answer one question; history is the earlier conversation, oldest first, and context its ConversationContext.

        deadline is the request's Deadline; without one each call has its own timeout only.
        search_query is the question rewritten to stand alone; only the search uses it, the model gets the question.
        Raises InvalidQuestionError for an empty or too long question
        (before any service is called), a KnowledgeServiceError when the
        documents cannot be retrieved, and an LLMError when the model fails.
        """

        question = clean_question(question)
        deadline = deadline or unlimited()

        # A message like "hi" or "ok" is too short to search, so the model answers it without documents
        sources = []
        if len(question) >= MIN_SEARCH_LENGTH:

            # Find the matching chunks, limited to the scope's department and service if it has them
            query = build_search_query(question, search_query, context)
            with deadline.step("search"):
                sources = self.rag_client.retrieve(
                    query,
                    department_id=self.service_scope.department_id,
                    service_id=self.service_scope.service_id,
                    request_id=request_id,
                    time_left=deadline.remaining() - SAVE_RESERVE_SECONDS - ANSWER_MIN_SECONDS,
                )

        # Build the messages and ask the model, labelled for LangSmith
        messages = build_rag_messages(question, sources, history, context)
        with deadline.step("answer"):
            answer_text = invoke_llm_in_time(
                self.provider,
                messages,
                lambda: deadline.remaining() - SAVE_RESERVE_SECONDS,
                config=build_trace_config(self.service_scope),
            )

        # Citizens are not shown where the answer came from, so drop any document numbers
        answer_text = remove_citations(answer_text)
        if not answer_text:
            raise LLMError("The model returned only document numbers")

        answer = self.build_answer(answer_text)
        self.log_answer(request_id, retrieved=len(sources))

        return answer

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


def build_search_query(question, search_query=None, context=None):
    """The text the knowledge search uses: the rewritten query, else the question with the active service, else the question."""

    # The rewritten query, cleaned again so the search never gets personal details or a long text
    rewritten = redact_text(search_query, MAX_SEARCH_QUERY_LENGTH)
    if rewritten is not None and len(rewritten) >= MIN_SEARCH_LENGTH:
        return rewritten

    # A follow-up such as "How much does it cost?" is searched with the service it refers to
    service = load_context(context).active_service
    query = question
    if service and service.casefold() not in question.casefold():
        prefixed = f"{service}: {question}"

        # The knowledge service refuses text over its limit, so a long question goes alone
        if len(prefixed) <= MAX_QUESTION_LENGTH:
            query = prefixed

    return query


def remove_citations(answer_text):
    """Remove document numbers such as [1] or [1, 3] from the answer text."""

    # Drop each marker with the space before it, so no gap is left before punctuation
    cleaned = CITATION_PATTERN.sub("", answer_text).strip()

    return cleaned
