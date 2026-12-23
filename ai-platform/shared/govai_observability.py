"""Content-free diagnostics and disabled external tracing for citizen requests."""

import logging
import math
import os
import re
import uuid

# Only reviewed, fixed events may keep their text. Unknown diagnostics retain the
# logger/level but never their message, arguments, traceback or arbitrary extras.

EVENTS = frozenset(
    {
        "agent failed",
        "application agent is on",
        "application agent needs memory; it stays off",
        "application answer read",
        "application flow unreadable",
        "application form version changed",
        "application model reply invalid",
        "application service changed",
        "application ticket missing",
        "application turn finished",
        "chat answer invalid",
        "chat answer unavailable",
        "chat graph failed",
        "chat request finished",
        "chunks embedded",
        "citizen ticket invalid",
        "conversation answer not saved",
        "conversation context not updated",
        "conversation context skipped, short of time",
        "conversation context unreadable, left out",
        "conversation memory is off",
        "conversation memory is on",
        "conversation storage unavailable",
        "conversation summary not updated",
        "conversation summary postponed, short of time",
        "conversation summary postponed, turns unavailable",
        "conversation turn not marked failed",
        "conversation turns unreadable, left out",
        "document already stored",
        "document deleted",
        "document extracted",
        "document stored in vector database",
        "document uploaded",
        "documents chunked",
        "embedding batch failed",
        "embedding request failed; retrying",
        "embedding stopped: authentication failed",
        "intent not read",
        "intent read",
        "intent skipped, short of time",
        "knowledge agent failed",
        "knowledge answer generated",
        "llm answer generated",
        "mcp tool called",
        "mcp tools client not closed cleanly",
        "mcp tools not closed",
        "message routed",
        "older document versions removed",
        "pdf extracted",
        "pdf has no extractable text; OCR is required",
        "pdf page extraction failed",
        "pdf skipped",
        "pipeline finished",
        "request rejected",
        "retrieve request failed",
        "retrieve request finished",
        "router failed",
        "semantic search finished",
        "short-term memory unreadable, rebuilt from conversation turns",
        "short-term memory not deleted",
        "short-term memory not compacted",
        "small talk answered",
    }
)
EXTRAS = frozenset(
    {
        "request_id",
        "scope",
        "intent",
        "error_type",
        "answer_length",
        "question_length",
        "max_turns",
        "retrieved",
        "results",
        "matches",
        "top_k",
        "attempt",
        "status_code",
        "delay_seconds",
        "duration_ms",
        "chunks",
        "embedded",
        "failed",
        "pages",
        "step_durations_ms",
        "total_ms",
        "steps_ms",
        "errors",
        "failure",
    }
)
STANDARD = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)
DROP = object()
TIMING_STEPS = frozenset(
    {"start", "restore", "intent", "context", "search", "answer", "summary", "save"}
)


def safe_extra(key, value):
    if key == "request_id":
        try:
            return str(uuid.UUID(value))
        except (TypeError, ValueError, AttributeError):
            return DROP
    if key == "intent":
        return value if value in (None, "chat", "clarify", "service_request") else DROP
    if key == "failure":
        return value if value in (None, "unavailable", "invalid_question") else DROP
    if key == "scope":
        return value if value == "govai_documents" else DROP
    if key == "error_type":
        if isinstance(value, str) and re.fullmatch(
            r"[A-Za-z]{1,40}(?:Error|Exception)", value
        ):
            return value
        return "Error"
    if key in ("steps_ms", "step_durations_ms") and isinstance(value, dict):
        return {
            name: number
            for name, number in value.items()
            if name in TIMING_STEPS and safe_number(number)
        }
    return value if safe_number(value) else DROP


def safe_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= 1_000_000_000
    )


def private_record(record):
    if record.name == "uvicorn.access":
        # Uvicorn's access formatter requires five arguments. Keep that contract
        # without retaining a citizen IP, URL, query string or request body.
        status = (
            record.args[4]
            if isinstance(record.args, tuple) and len(record.args) == 5
            else 0
        )
        status = status if isinstance(status, int) and 100 <= status <= 599 else 0
        record.msg = '%s - "%s %s HTTP/%s" %d'
        record.args = ("[client]", "REQUEST", "[path]", "1.1", status)
        record.exc_info = record.exc_text = record.stack_info = None
        return record
    if not isinstance(record.msg, str) or record.msg not in EVENTS:
        record.msg = "diagnostic event suppressed"
    record.args = ()
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None
    record.__dict__.pop("message", None)
    return record


class PrivacyFilter(logging.Filter):
    def filter(self, record):
        private_record(record)
        for key in tuple(record.__dict__):
            if key in STANDARD:
                continue
            if key not in EXTRAS:
                record.__dict__.pop(key, None)
                continue
            cleaned = safe_extra(key, record.__dict__[key])
            if cleaned is DROP:
                record.__dict__.pop(key, None)
            else:
                record.__dict__[key] = cleaned
        return True


# Configure once on startup and refresh handler filters at each ASGI boundary.
# A record factory protects message/exception text even on handlers added later.


def configure_privacy():
    os.environ["OTEL_SDK_DISABLED"] = "true"
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "false"
    for name in ("LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS"):
        os.environ[name] = "true"
    previous = logging.getLogRecordFactory()
    if not getattr(previous, "govai_private", False):

        def factory(*args, **kwargs):
            return private_record(previous(*args, **kwargs))

        factory.govai_private = True
        logging.setLogRecordFactory(factory)
    handlers = list(logging.getLogger().handlers)
    for logger in list(logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            handlers.extend(logger.handlers)
    for handler in handlers:
        if not any(isinstance(item, PrivacyFilter) for item in handler.filters):
            handler.addFilter(PrivacyFilter())


class CitizenPrivacyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from langsmith import tracing_context

        configure_privacy()

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in (b"cache-control", b"pragma")
                ]
                message = {
                    **message,
                    "headers": headers
                    + [
                        (b"cache-control", b"no-store"),
                        (b"pragma", b"no-cache"),
                    ],
                }
            await send(message)

        # The explicit context wins over environment/debug tracing flags and is
        # inherited by synchronous worker threads and asynchronous streaming tasks.
        with tracing_context(enabled=False, parent=False):
            await self.app(scope, receive, private_send)
