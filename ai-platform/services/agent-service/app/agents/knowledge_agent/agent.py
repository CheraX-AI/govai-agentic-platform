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
from app.agents.validation import MAX_QUESTION_LENGTH, MIN_SEARCH_LENGTH, clean_question
from app.context.models import MAX_SEARCH_QUERY_LENGTH, load_context, redact_text
from app.deadline import unlimited
from app.llm.config import load_llm_settings
from app.llm.exceptions import LLMError
from app.llm.provider import astream_llm, create_llm_provider, invoke_llm_in_time, stream_llm
from app.tools.knowledge_rag_client import create_rag_client

logger = logging.getLogger(__name__)

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Low, so answers stay close to the retrieved documents
KNOWLEDGE_TEMPERATURE = 0.1

# A document number the model may still write, e.g. [2] or [1, 3], with the space before it
CITATION_PATTERN = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")

# Seconds kept back after the answer for saving it and replying
SAVE_RESERVE_SECONDS = 2

# The search never takes the time the answer needs
ANSWER_MIN_SECONDS = 6

# The extra rewrite call is skipped when the request would then be short of time
REWRITE_MIN_SECONDS = 12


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

    def answer(self, question, request_id=None, history=(), context=None, deadline=None, search_query=None, on_text=None):
        """Answer one question; history is the earlier conversation, oldest first, and context its ConversationContext.

        deadline is the request's Deadline; without one each call has its own timeout only.
        search_query is the question rewritten to stand alone; only the search uses it, the model gets the question.
        on_text, when given, receives the answer's new text as it streams, without document numbers.
        Raises InvalidQuestionError for an empty or too long question
        (before any service is called), a KnowledgeServiceError when the
        documents cannot be retrieved, and an LLMError when the model fails.
        """

        question = clean_question(question)
        deadline = deadline or unlimited()

        # Without a query from the context step, a follow-up such as "Online" is rewritten to stand alone
        if search_query is None and deadline.remaining() >= REWRITE_MIN_SECONDS:
            search_query = self.rewrite_search_query(question, history, request_id)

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
            if on_text is None:
                answer_text = invoke_llm_in_time(
                    self.provider,
                    messages,
                    lambda: deadline.remaining() - SAVE_RESERVE_SECONDS,
                    config=build_trace_config(self.service_scope),
                )
            else:
                answer_text = self.stream_answer(messages, on_text)

        # Citizens are not shown where the answer came from, so drop any document numbers
        answer_text = remove_citations(answer_text)
        if not answer_text:
            raise LLMError("The model returned only document numbers")

        answer = self.build_answer(answer_text)
        self.log_answer(request_id, retrieved=len(sources))

        return answer

    async def aanswer(self, question, request_id=None, history=(), on_text=None, context=None, search_query=None):
        """Async streaming counterpart; same retrieval scope, prompts and citation policy."""
        question = clean_question(question)
        sources = []
        if len(question) >= MIN_SEARCH_LENGTH:
            sources = await self.rag_client.aretrieve(
                build_search_query(question, search_query, context), department_id=self.service_scope.department_id,
                service_id=self.service_scope.service_id, request_id=request_id,
            )
        messages = build_rag_messages(question, sources, history, context)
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

    def rewrite_search_query(self, question, history, request_id):

        # The first question of a conversation is already standalone
        if not history:
            return None

        try:
            # Resolve what the follow-up refers to from the recent chat
            labels = {"service_scope": self.service_scope.scope_id}
            query = rewrite_query(self.provider, question, history, labels)

        except LLMError as error:
            # Searching with the citizen's own words is still better than no answer
            logger.warning("query rewrite failed", extra={"request_id": request_id, "error_type": type(error).__name__})
            return None

        # An empty rewrite is no use; keep the citizen's words
        return query or None

    def stream_answer(self, messages, on_text):

        # Unfinished document numbers are held back, so streamed text never shows one; raw model tokens are never sent
        published = ""

        def publish(raw):
            nonlocal published
            cleaned = remove_citations(stable_partial_text(raw))
            if not cleaned.startswith(published):
                raise LLMError("Unstable partial answer")
            delta = cleaned[len(published):]
            if delta and (not published or len(delta.encode("utf-8")) >= 64):
                on_text(delta)
                published = cleaned

        answer_text = stream_llm(self.provider, messages, publish, config=build_trace_config(self.service_scope))

        # The rest of the answer after the last streamed part
        final = remove_citations(answer_text)
        if not final.startswith(published):
            raise LLMError("Unstable final answer")
        if final[len(published):]:
            on_text(final[len(published):])

        return answer_text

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
