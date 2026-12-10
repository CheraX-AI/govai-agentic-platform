"""The Knowledge Agent: rewrites the question for search, retrieves documents, and answers only from them."""

import logging
import re
from pathlib import Path

from app.agents.knowledge_agent.prompts import (
    AVAILABLE_DOCUMENTS_SCOPE,
    PROMPT_VERSION,
    build_rag_messages,
    build_trace_config,
)
from app.agents.knowledge_agent.rewrite import rewrite_query
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.validation import MIN_SEARCH_LENGTH, clean_question
from app.llm.exceptions import LLMError
from app.llm.config import load_llm_settings
from app.llm.provider import create_llm_provider, invoke_llm
from app.tools.knowledge_rag_client import create_rag_client

logger = logging.getLogger(__name__)

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Low, so answers stay close to the retrieved documents
KNOWLEDGE_TEMPERATURE = 0.1

# A document number the model may still write, e.g. [2] or [1, 3], with the space before it
CITATION_PATTERN = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")


# Agent

class KnowledgeAgent:
    """Answers questions from the documents the knowledge service returns."""

    def __init__(self, provider, rag_client, service_scope=AVAILABLE_DOCUMENTS_SCOPE):

        self.provider = provider
        self.rag_client = rag_client
        self.service_scope = service_scope

    def answer(self, question, request_id=None, history=()):
        """Answer one question; history is the earlier conversation, oldest first.

        Raises InvalidQuestionError for an empty or too long question
        (before any service is called), a KnowledgeServiceError when the
        documents cannot be retrieved, and an LLMError when the model fails.
        """

        question = clean_question(question)

        # A follow-up such as "Online" is searched as a standalone query
        search_query = self.search_query(question, history, request_id)

        # A message like "hi" or "ok" is too short to search, so the model answers it without documents
        sources = []
        if len(search_query) >= MIN_SEARCH_LENGTH:

            # Find the matching chunks, limited to the scope's department and service if it has them
            sources = self.rag_client.retrieve(
                search_query,
                department_id=self.service_scope.department_id,
                service_id=self.service_scope.service_id,
                request_id=request_id,
            )

        # Build the messages and ask the model, labelled for LangSmith
        messages = build_rag_messages(question, sources, history)
        answer_text = invoke_llm(self.provider, messages, config=build_trace_config(self.service_scope))

        # Citizens are not shown where the answer came from, so drop any document numbers
        answer_text = remove_citations(answer_text)
        if not answer_text:
            raise LLMError("The model returned only document numbers")

        answer = self.build_answer(answer_text)
        self.log_answer(request_id, retrieved=len(sources))

        return answer

    # Helper methods

    def search_query(self, question, history, request_id):

        # The first question of a conversation is already standalone
        if not history:
            return question

        try:
            # Resolve what the follow-up refers to from the recent chat
            labels = {"service_scope": self.service_scope.scope_id}
            query = rewrite_query(self.provider, question, history, labels)

        except LLMError as error:
            # Searching with the citizen's own words is still better than no answer
            logger.warning("query rewrite failed", extra={"request_id": request_id, "error_type": type(error).__name__})
            return question

        # An empty rewrite is no use; keep the citizen's words
        if not query:
            return question

        return query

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
    """Build the Knowledge Agent with the RAG client and its own Azure OpenAI client from .env."""

    # The RAG client first: it needs no connection to be created
    rag_client = create_rag_client(env_file=env_file)

    # Grounded answers use a fixed low temperature, whatever LLM_TEMPERATURE says for the other agents
    settings = load_llm_settings(env_file=env_file)
    settings = settings.model_copy(update={"temperature": KNOWLEDGE_TEMPERATURE})
    provider = create_llm_provider(settings)

    agent = KnowledgeAgent(provider=provider, rag_client=rag_client)

    return agent


def remove_citations(answer_text):
    """Remove document numbers such as [1] or [1, 3] from the answer text."""

    # Drop each marker with the space before it, so no gap is left before punctuation
    cleaned = CITATION_PATTERN.sub("", answer_text).strip()

    return cleaned
