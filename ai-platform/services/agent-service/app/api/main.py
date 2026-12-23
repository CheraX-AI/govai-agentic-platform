"""Internal agent API that core-service calls: chat, conversation history, and GET /health."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from govai_observability import CitizenPrivacyMiddleware, configure_privacy
from langchain_core.messages import HumanMessage

from app.agents.application_agent.agent import create_application_agent
from app.agents.orchestrator.constants import CITIZEN_TICKET_KEY, FAILURE_UNAVAILABLE
from app.agents.orchestrator.workflow import build_graph, create_agents
from app.api.auth import read_citizen_ticket, require_citizen
from app.api.blocks import answer_blocks, application_blocks, saved_blocks
from app.api.config import load_api_settings
from app.api.conversations import router as conversations_router
from app.api.extraction import build_extraction
from app.api.extraction import router as extraction_router
from app.api.responses import (
    busy,
    json_response,
    not_found,
    read_request_id,
    unavailable,
)
from app.api.schemas import ChatRequest, ChatResponse, answer_sources, to_chat_response
from app.api.streaming import STREAM_MEDIA, CancellableStreamingResponse, astream_answer
from app.context.extractor import create_context_extractor
from app.context.summarizer import create_summarizer
from app.conversations.application import application_record
from app.conversations.citations import make_citation_bundle, saved_sources
from app.conversations.models import ConversationBusyError, ConversationNotFoundError
from app.conversations.service import ConversationService
from app.conversations.store import open_conversation_store
from app.deadline import BUDGET_HEADER, Deadline, budget_seconds
from app.llm.exceptions import UnsafeOutputError
from app.llm.safety import checked_output, safe_saved_answer
from app.memory.checkpointer import close_checkpointer, open_checkpointer
from app.memory.config import load_memory_settings
from app.memory.encryption import build_key_ring, create_serializer
from app.memory.window import SUMMARY_PENDING_TURNS, question_message
from app.tools.mcp_application_tools import McpToolsFactory
from app.tools.mcp_config import load_mcp_settings

logger = logging.getLogger(__name__)

CHAT_PATH = "/api/v1/chat"
HEALTH_PATH = "/health"

# Error bodies: short, fixed, and never holding the question

INVALID_REQUEST_DETAIL = (
    'The body must be {"message": "<question>"} with 1-1000 characters, '
    'and an optional "conversation_id" and "message_id" (lowercase UUIDs).'
)
INVALID_QUERY_DETAIL = "The request is invalid."


# Public functions


def create_app(graph=None, settings=None, memory_graph=None, conversations=None, extraction=None):
    """Create the API. Tests pass fakes; otherwise everything is built from .env.

    graph answers without memory. memory_graph has the PostgreSQL checkpointer, and
    conversations is the ConversationService; both are None when memory is off (then
    nothing is stored and no conversation ID is returned). extraction is the
    ExtractionRuntime, None when document extraction is off.
    """

    configure_privacy()

    @asynccontextmanager
    async def lifespan(app):

        # Settings first: a missing token must stop startup before the LLM client is made

        app.state.settings = settings if settings is not None else load_api_settings()

        # Tests pass their graphs; otherwise build them, with memory when it is configured

        checkpointer = None
        tools_factory = None
        if graph is not None:
            app.state.graph, app.state.memory_graph, app.state.conversations = (
                graph,
                memory_graph,
                conversations,
            )
            app.state.extraction = extraction
        else:
            (
                app.state.graph,
                app.state.memory_graph,
                app.state.conversations,
                checkpointer,
                tools_factory,
            ) = build_graphs()
            app.state.extraction = build_extraction()

        yield

        # Close both database pools and the MCP tools
        if app.state.conversations is not None:
            app.state.conversations.close()
        if checkpointer is not None:
            close_checkpointer(checkpointer)
        if tools_factory is not None:
            try:
                tools_factory.close()
            except Exception as error:  # noqa: BLE001
                # Cleanup diagnostics retain the error type, never remote details.

                logger.warning(
                    "mcp tools not closed", extra={"error_type": type(error).__name__}
                )

    # No interactive docs: the API is internal and its contract is in schemas.py

    app = FastAPI(
        title="GovAI Agent API (internal)",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_exception_handler(RequestValidationError, handle_invalid_request)
    app.add_middleware(CitizenPrivacyMiddleware)
    app.include_router(conversations_router)
    app.include_router(extraction_router)

    @app.get(HEALTH_PATH)
    def health():

        return {"status": "ok"}

    @app.post(CHAT_PATH, response_model=ChatResponse, response_model_exclude_none=True)
    def chat(
        body: ChatRequest, request: Request, subject: str = Depends(require_citizen)
    ):

        # Use core-service's request ID, so one question can be followed through every service

        request_id = read_request_id(request)
        metadata = {"request_id": request_id}

        # The citizen ticket is optional; only the Application Agent uses it
        ticket = read_citizen_ticket(request)

        # The time core-service will still wait, never more than the agent's own deadline

        settings = request.app.state.settings
        deadline = Deadline(
            budget_seconds(
                request.headers.get(BUDGET_HEADER), settings.request_deadline_seconds
            )
        )

        # Memory off: answer the question alone; nothing is stored and no ID is returned

        if request.app.state.conversations is None:
            if request.headers.get("accept") == STREAM_MEDIA:
                # Memory-off mode returns no conversation ID, matching the JSON path.

                stateless = body.model_copy(update={"conversation_id": None})
                return CancellableStreamingResponse(
                    astream_answer(
                        request.app.state.graph,
                        stateless,
                        metadata,
                        settings.structured_blocks,
                    ),
                    media_type=STREAM_MEDIA,
                    headers={
                        "X-Request-ID": request_id,
                        "Cache-Control": "no-store",
                        "X-Accel-Buffering": "no",
                    },
                )
            response = answer_without_memory(
                request.app.state, body, metadata, deadline
            )
        else:
            response = answer_in_conversation(
                request.app.state, body, subject, metadata, deadline, ticket
            )

        return response

    return app


# Helper functions


def build_graphs():

    # The Application Agent settings are read first, so a bad value stops startup
    mcp_settings = load_mcp_settings()

    # One set of agents shared by both graphs
    agents = create_agents()
    graph = build_graph(**agents)

    # Memory is off when AGENT_MEMORY_DATABASE_URL is blank

    settings = load_memory_settings()
    if settings is None:
        logger.info("conversation memory is off")
        if mcp_settings is not None:
            logger.warning("application agent needs memory; it stays off")
        return graph, None, None, None, None

    # An unreachable or unprepared memory database stops startup

    ring = build_key_ring(settings)
    store = open_conversation_store(settings, ring)
    try:
        checkpointer = open_checkpointer(settings, create_serializer(ring))
    except Exception:
        store.close()
        raise

    conversations = ConversationService(
        store,
        checkpointer,
        settings.max_turns,
        settings.in_flight_seconds,
        settings.replay_seconds,
        SUMMARY_PENDING_TURNS,
    )

    # The Application Agent is built only with memory, because an application spans turns
    options = {}
    tools_factory = None
    if mcp_settings is not None:
        tools_factory = McpToolsFactory(mcp_settings)

    try:
        if tools_factory is not None:
            options = {
                "application_agent": create_application_agent(),
                "application_tools_factory": tools_factory,
            }

        # The context and summary nodes need memory, so their LLM clients are made only here
        memory_graph = build_graph(
            **agents,
            checkpointer=checkpointer,
            max_turns=settings.max_turns,
            context_extractor=create_context_extractor(),
            summarizer=create_summarizer(settings.summary_max_tokens),
            # The summary reads older turns from PostgreSQL through the conversation service
            turn_source=conversations,
            **options,
        )

    except Exception:
        if tools_factory is not None:
            tools_factory.close()
        raise

    logger.info("conversation memory is on", extra={"max_turns": settings.max_turns})
    if tools_factory is not None:
        logger.info("application agent is on")

    return graph, memory_graph, conversations, checkpointer, tools_factory


def answer_without_memory(state, body, metadata, deadline):

    request_id = metadata["request_id"]

    # Without memory there is no conversation to continue; a 404 makes the app start a new chat

    if body.conversation_id is not None:
        return not_found(request_id)

    try:
        config = {"metadata": metadata, "configurable": {"deadline": deadline}}
        result = state.graph.invoke(
            {"messages": [HumanMessage(content=body.message)]}, config=config
        )
    except Exception as error:  # noqa: BLE001
        # Public boundary: return only the fixed service error.

        log_graph_failure(request_id, error)
        return unavailable(request_id)

    reply = build_reply(result, None, request_id, state.settings.structured_blocks)
    if reply is None:
        return unavailable(request_id)

    log_finished(request_id, result, deadline)
    response = json_response(reply.model_dump(exclude_none=True), request_id)

    return response


def answer_in_conversation(state, body, subject, metadata, deadline, ticket=None):

    request_id = metadata["request_id"]
    conversations = state.conversations

    try:
        # Save the question as pending before the model is asked (a new conversation when no ID was
        # sent)

        with deadline.step("start"):
            started = conversations.start(
                subject, body.conversation_id, body.message, body.message_id
            )

    except ConversationNotFoundError:
        return not_found(request_id)

    except ConversationBusyError:
        return busy(request_id)

    except Exception as error:  # noqa: BLE001
        # Public boundary: return only the fixed service error.

        logger.warning(
            "conversation storage unavailable",
            extra={"request_id": request_id, "error_type": type(error).__name__},
        )
        return unavailable(request_id)

    # A quick repeat of an answered question gets the stored answer; the model is not asked again

    if started.replayed_answer is not None:
        answer = safe_saved_answer(started.replayed_answer, body.message)
        blocks = None
        if state.settings.structured_blocks:
            blocks = saved_blocks(answer, getattr(started, "replayed_application", None))
        reply = to_chat_response(
            answer,
            started.conversation_id,
            blocks=blocks,
            sources=saved_sources(answer, getattr(started, "replayed_citations", None)),
        )
        response = json_response(reply.model_dump(exclude_none=True), request_id)
        return response

    metadata["conversation_id"] = started.conversation_id

    try:
        result = run_in_conversation(
            state, started, body.message, metadata, deadline, ticket
        )
    except Exception as error:  # noqa: BLE001
        log_graph_failure(request_id, error)
        conversations.fail(started)
        return unavailable(request_id)

    reply = build_reply(
        result, started.conversation_id, request_id, state.settings.structured_blocks
    )
    if reply is None:
        conversations.fail(started)
        return unavailable(request_id)

    # Advice for an empty or too long question is shown but not kept, like a failed turn

    if result.get("failure") is not None:
        conversations.fail(started)
    else:
        try:
            # No answer is returned before it is saved; it is saved even when core-service stopped
            # waiting, so a retry replays it

            with deadline.step("save"):
                knowledge = result.get("knowledge_answer") or {}
                bundle = make_citation_bundle(reply.answer, knowledge.get("provenance"))
                if reply.sources and bundle is None:
                    raise ValueError("Source references require saved provenance")

                # The application flow, choices and card go with the answer, for a restore and for history
                extra = {}
                if bundle is not None:
                    extra["citation_bundle"] = bundle
                application = application_record(
                    result.get("application"), result.get("reply_options"), result.get("draft_card")
                )
                if application is not None:
                    extra["application"] = application
                conversations.complete(started, reply.answer, result.get("context"), **extra)
        except Exception as error:  # noqa: BLE001
            # Public boundary: return only the fixed service error.

            logger.warning(
                "conversation answer not saved",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return unavailable(request_id)

    log_finished(request_id, result, deadline)
    response = json_response(reply.model_dump(exclude_none=True), request_id)

    return response


def run_in_conversation(state, started, question, metadata, deadline, ticket=None):

    # The checkpoint holds the earlier turns and context; when it is missing or out of date
    # PostgreSQL restores them

    conversations = state.conversations
    with deadline.step("restore"):
        graph_input = conversations.earlier_state(started)
    graph_input["messages"] = graph_input["messages"] + [
        question_message(question, started.turn_id)
    ]

    # The draft card and choices belong to one reply; the checkpoint must not carry them to the next
    graph_input["reply_options"] = None
    graph_input["draft_card"] = None

    # One thread per conversation; the checkpoint is saved once, when the run ends, tagged with its
    # turn and attempt

    config = {
        "metadata": {**metadata, **conversations.run_metadata(started)},
        "configurable": {"thread_id": started.conversation_id, "deadline": deadline},
    }

    # Keep the opaque ticket in run configuration, outside checkpoint and trace
    # metadata. Only the Application Agent's tools consume it.

    if ticket is not None:
        config["configurable"][CITIZEN_TICKET_KEY] = ticket
    result = state.memory_graph.invoke(graph_input, config=config, durability="exit")

    return result


def reply_blocks(result, text):

    # An Application Agent turn brings its own card and choices; any other answer is laid out from its text
    options = result.get("reply_options")
    card = result.get("draft_card")
    if options or card:
        blocks = application_blocks(text, options, card)
        return blocks

    blocks = answer_blocks(text, result.get("intent"), result.get("failure"))

    return blocks


def build_reply(result, conversation_id, request_id, structured=False):

    # The RAG or the LLM failed: a status code, so core-service does not show it as an answer

    if result.get("failure") == FAILURE_UNAVAILABLE:
        logger.warning("chat answer unavailable", extra={"request_id": request_id})
        return None

    try:
        # An answer, or advice on how to ask (an empty or too long question), with blocks when they
        # are on

        text = checked_output(reply_text(result))
        blocks = reply_blocks(result, text) if structured and text else None
        reply = to_chat_response(
            text, conversation_id, blocks=blocks, sources=answer_sources(result, text)
        )

    except (ValueError, UnsafeOutputError) as error:
        # e.g. an empty answer; Pydantic's message holds the answer, so log only the type

        logger.error(
            "chat answer invalid",
            extra={"request_id": request_id, "error_type": type(error).__name__},
        )
        return None

    return reply


def reply_text(result):

    # The reply message's text, or None when the graph made no reply

    reply = result.get("reply")
    text = reply.content if reply is not None else None

    return text


def log_graph_failure(request_id, error):

    # The graph handles agent errors itself, so this is a bug or a broken dependency

    logger.error(
        "chat graph failed",
        extra={"request_id": request_id, "error_type": type(error).__name__},
    )


def log_finished(request_id, result, deadline):

    # Step durations in milliseconds, for p50/p95/p99; never any question or answer text

    logger.info(
        "chat request finished",
        extra={
            "request_id": request_id,
            "route": result.get("route"),
            "failure": result.get("failure"),
            "intent": result.get("intent"),
            "total_ms": deadline.total_ms(),
            "steps_ms": dict(deadline.timings),
        },
    )


def handle_invalid_request(request, error):

    # FastAPI's default 422 body repeats the input, which is the citizen's question

    logger.warning(
        "request rejected",
        extra={"request_id": read_request_id(request), "errors": len(error.errors())},
    )

    detail = (
        INVALID_REQUEST_DETAIL
        if request.url.path == CHAT_PATH
        else INVALID_QUERY_DETAIL
    )
    response = JSONResponse(status_code=422, content={"detail": detail})

    return response


# The app uvicorn runs; the graph and settings are built when it starts, not on import

app = create_app()
