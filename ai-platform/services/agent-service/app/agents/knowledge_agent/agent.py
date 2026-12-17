"""The Knowledge Agent: retrieves documents, asks the LLM, and returns an answer that does not
name its sources.
"""

import logging
import os
import re
from pathlib import Path

from app.agents.knowledge_agent.grounding import validate_grounded_answer
from app.agents.knowledge_agent.prompts import (
    AVAILABLE_DOCUMENTS_SCOPE,
    PROMPT_VERSION,
    build_rag_messages,
    build_trace_config,
)
from app.agents.knowledge_agent.rewrite import rewrite_query
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.constants import INSUFFICIENT_KNOWLEDGE_REPLY
from app.agents.validation import (
    MAX_QUESTION_LENGTH,
    MIN_SEARCH_LENGTH,
    clean_question,
)
from app.context.models import MAX_SEARCH_QUERY_LENGTH, load_context, redact_text
from app.deadline import unlimited
from app.llm.config import load_llm_settings
from app.llm.exceptions import LLMError
from app.llm.provider import (
    astream_llm,
    create_llm_provider,
    invoke_llm_in_time,
    stream_llm,
)
from app.llm.safety import checked_output, safety_reply, screen_sources, suspicious_text
from app.tools.knowledge_rag_client import (
    KnowledgeServiceConfigError,
    create_rag_client,
)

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


# Agent


class KnowledgeAgent:
    """Answers questions from the documents the knowledge service returns."""

    def __init__(
        self,
        provider,
        rag_client,
        service_scope=AVAILABLE_DOCUMENTS_SCOPE,
        grounding_enabled=False,
    ):

        self.provider = provider
        self.rag_client = rag_client
        self.service_scope = service_scope
        if grounding_enabled:
            settings = getattr(rag_client, "settings", None)
            if settings is None or settings.max_distance is None:
                raise KnowledgeServiceConfigError(
                    "Grounding requires a calibrated retrieval cutoff"
                )
        self.grounding_enabled = grounding_enabled

    def answer(
        self,
        question,
        request_id=None,
        history=(),
        context=None,
        deadline=None,
        search_query=None,
        on_text=None,
    ):
        """Answer one question; history is the earlier conversation, oldest first, and context
        its ConversationContext.

        deadline is the request's Deadline; without one each call has its own timeout only.
        search_query is the question rewritten to stand alone; only the search uses it, the
        model gets the question. on_text, when given, receives the answer's new text as it
        streams, without document numbers. Raises InvalidQuestionError for an empty or too
        long question (before any service is called), a KnowledgeServiceError when the
        documents cannot be retrieved, and an LLMError when the model fails.
        """

        question = clean_question(question)
        deadline = deadline or unlimited()

        # Standalone callers receive the same local screening as the graph.

        if suspicious_text(question, allow_explanation=True):
            return self.build_answer(safety_reply(question))

        # Preserve Dev's follow-up rewrite, through the same masked provider boundary.

        if search_query is None and deadline.remaining() >= REWRITE_MIN_SECONDS:
            search_query = self.rewrite_search_query(question, history, request_id)

        # A message like "hi" or "ok" is too short to search, so the model answers it without
        # documents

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
                    time_left=deadline.remaining()
                    - SAVE_RESERVE_SECONDS
                    - ANSWER_MIN_SECONDS,
                )

        # Reject whole suspect passages before they can influence generation.
        # If every retrieved passage is rejected, make no answer-model call.

        accepted = screen_sources(sources)
        if sources and not accepted:
            return self.build_answer(safety_reply(question, documents=True))
        sources = accepted

        # Service guidance needs passing evidence. Small-talk and memory routing
        # remain separate graph paths; never relax this check for a follow-up.

        if len(question) >= MIN_SEARCH_LENGTH and not sources:
            return self.build_answer(INSUFFICIENT_KNOWLEDGE_REPLY)

        # Build the messages and ask the model, labelled for LangSmith

        messages = build_rag_messages(question, sources, history, context)
        if self.grounding_enabled and sources:
            messages = build_rag_messages(
                question, sources, history, context, grounded=True
            )
        with deadline.step("answer"):
            if on_text is None:
                answer_text = invoke_llm_in_time(
                    self.provider,
                    messages,
                    lambda: deadline.remaining() - SAVE_RESERVE_SECONDS,
                    config=build_trace_config(self.service_scope),
                )
            elif self.grounding_enabled and sources:
                answer_text = stream_llm(
                    self.provider,
                    messages,
                    lambda text: None,
                    config=build_trace_config(self.service_scope),
                )
            else:
                answer_text = self.stream_answer(messages, on_text)

        # Structured claims are checked before text or citations leave this agent.

        if self.grounding_enabled and sources:
            validated = validate_grounded_answer(answer_text, sources)
            if on_text:
                on_text(validated.answer)
            return self.build_answer(
                validated.answer,
                validated.sources or None,
                validated.provenance or None,
            )

        # The legacy path removes document numbers until grounding is enabled.

        answer_text = remove_citations(answer_text)
        if not answer_text:
            raise LLMError("The model returned only document numbers")
        checked_output(answer_text)

        answer = self.build_answer(answer_text)
        self.log_answer(request_id, retrieved=len(sources))

        return answer

    async def aanswer(
        self,
        question,
        request_id=None,
        history=(),
        on_text=None,
        context=None,
        search_query=None,
    ):
        """Async streaming counterpart; same retrieval scope, prompts and citation policy."""
        question = clean_question(question)
        if suspicious_text(question, allow_explanation=True):
            return self.build_answer(safety_reply(question))
        sources = []
        if len(question) >= MIN_SEARCH_LENGTH:
            sources = await self.rag_client.aretrieve(
                build_search_query(question, search_query, context),
                department_id=self.service_scope.department_id,
                service_id=self.service_scope.service_id,
                request_id=request_id,
            )
        accepted = screen_sources(sources)
        if sources and not accepted:
            return self.build_answer(safety_reply(question, documents=True))
        if len(question) >= MIN_SEARCH_LENGTH and not accepted:
            return self.build_answer(INSUFFICIENT_KNOWLEDGE_REPLY)
        messages = build_rag_messages(question, accepted, history, context)
        if self.grounding_enabled and accepted:
            messages = build_rag_messages(
                question, accepted, history, context, grounded=True
            )

        # Even alternate adapters cannot publish unchecked partial text here.

        raw = await astream_llm(
            self.provider,
            messages,
            lambda text: None,
            config=build_trace_config(self.service_scope),
        )
        if self.grounding_enabled and accepted:
            validated = validate_grounded_answer(raw, accepted)
            if on_text:
                on_text(validated.answer)
            return self.build_answer(
                validated.answer,
                validated.sources or None,
                validated.provenance or None,
            )
        answer_text = checked_output(remove_citations(raw))
        if on_text:
            on_text(answer_text)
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

            logger.warning(
                "query rewrite failed",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return None

        # An empty rewrite is no use; keep the citizen's words

        return query or None

    def stream_answer(self, messages, on_text):

        # Hold all text until citation cleanup and output validation both finish.
        # Removing a citation must not assemble a previously split unsafe scheme.

        answer_text = stream_llm(
            self.provider,
            messages,
            lambda text: None,
            config=build_trace_config(self.service_scope),
        )
        final = checked_output(remove_citations(answer_text))
        on_text(final)

        return answer_text

    def build_answer(self, answer_text, sources=None, provenance=None):

        # The answer with the scope and prompt version that produced it

        answer = KnowledgeAnswer(
            answer=answer_text,
            scope=self.service_scope.scope_id,
            prompt_version=PROMPT_VERSION,
            sources=sources,
            provenance=provenance,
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

    # The Azure OpenAI chat model

    settings = load_llm_settings(env_file=env_file)
    settings = settings.model_copy(update={"temperature": KNOWLEDGE_TEMPERATURE})
    provider = create_llm_provider(settings)

    mode = os.environ.get("AGENT_GROUNDING_ENABLED", "false").strip().lower()
    if mode not in ("true", "false"):
        raise KnowledgeServiceConfigError(
            "AGENT_GROUNDING_ENABLED must be true or false"
        )
    agent = KnowledgeAgent(
        provider=provider, rag_client=rag_client, grounding_enabled=mode == "true"
    )

    return agent


def build_search_query(question, search_query=None, context=None):
    """The text the knowledge search uses: the rewritten query, else the question with the active
    service, else the question.
    """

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
