"""Version 1 NDJSON transport; release buffered text only after final checks."""

import asyncio
import json

import anyio
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage

from app.agents.orchestrator.constants import FAILURE_UNAVAILABLE
from app.api.blocks import answer_blocks
from app.api.schemas import answer_sources, to_chat_response
from app.llm.safety import checked_output

STREAM_MEDIA = "application/x-ndjson"


def stream_frame(kind, **values):
    return json.dumps({"v": 1, "type": kind, **values}, ensure_ascii=False) + "\n"


class StreamState:
    """Shared bounds and final-answer integrity for sync and async iteration."""

    def __init__(self, conversation_id, structured=False):
        self.conversation_id = conversation_id
        self.structured = structured
        self.text = ""
        self.count = 0
        self.final = None
        self.knowledge_answer = None
        self.intent = None
        self.failure = None

    def accept(self, mode, data):
        if mode == "custom":
            if not isinstance(data, str) or not data:
                raise ValueError("Invalid text event")
            self.text += data
            self.count += 1
            if len(self.text.encode("utf-8")) > 32768 or self.count > 2047:
                raise ValueError("Stream limit")

            # Partial text is private to this request until complete() succeeds.

            return
        if mode == "updates":
            for update in data.values():
                # LangGraph emits None when a validation node makes no changes.

                if update is None:
                    continue
                if (
                    not isinstance(update, dict)
                    or update.get("failure") == FAILURE_UNAVAILABLE
                ):
                    raise ValueError("No completed answer")
                if update.get("intent") is not None:
                    self.intent = update["intent"]
                if "knowledge_answer" in update:
                    self.knowledge_answer = update["knowledge_answer"]
                if update.get("messages"):
                    self.final = to_chat_response(
                        update["messages"][-1].content, self.conversation_id
                    )
                    self.failure = update.get("failure")
        return

    def complete(self):
        final = self.final
        if (
            final is None
            or len(final.answer.encode("utf-8")) > 32768
            or (self.text and final.answer != self.text)
        ):
            raise ValueError("Invalid completed answer")
        checked_output(final.answer)
        sources = answer_sources(
            {"knowledge_answer": self.knowledge_answer}, final.answer
        )

        # Blocks and citations go only in the checked final reply; text stays plain.

        blocks = None
        if self.structured:
            blocks = answer_blocks(final.answer, self.intent, self.failure)
        final = to_chat_response(
            final.answer, self.conversation_id, blocks=blocks, sources=sources
        )
        return stream_frame(
            "complete", reply=final.model_dump(mode="json", exclude_none=True)
        )


def stream_answer(graph, body, metadata, structured=False):
    state = StreamState(body.conversation_id, structured)
    try:
        for mode, data in graph.stream(
            {"messages": [HumanMessage(content=body.message)]},
            config={"metadata": metadata, "configurable": {"govai_stream": True}},
            stream_mode=["custom", "updates"],
        ):
            frame = state.accept(mode, data)
            if frame:
                yield frame
        completed = state.complete()
        if state.text:
            yield stream_frame("text", text=state.text)
        yield completed
    except Exception:  # noqa: BLE001
        # Stream failures must emit a content-free error frame.
        # Never serialize exception details, graph state, sources or prompts.

        yield stream_frame("error")


async def astream_answer(graph, body, metadata, structured=False):
    """Cancellation-aware iteration with the same validated v1 wire contract."""
    iterator = graph.astream(
        {"messages": [HumanMessage(content=body.message)]},
        config={"metadata": metadata, "configurable": {"govai_stream": True}},
        stream_mode=["custom", "updates"],
    )
    state = StreamState(body.conversation_id, structured)
    try:
        async for mode, data in iterator:
            frame = state.accept(mode, data)
            if frame:
                yield frame
        completed = state.complete()
        if state.text:
            yield stream_frame("text", text=state.text)
        yield completed
    except Exception:  # noqa: BLE001
        # Stream failures must emit a content-free error frame.

        yield stream_frame("error")
    finally:
        with anyio.move_on_after(2, shield=True):
            await iterator.aclose()


# StreamingResponse's ASGI >= 2.4 path detects disconnect only on a write. Own a
# receive watcher too, so Stop before the first model token cancels pending work.


class CancellableStreamingResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):

        # Use a single cancellation of the producer. Repeated level cancellation
        # can interrupt LangGraph's child-task cleanup and leave model work alive.

        producer = asyncio.create_task(self.stream_response(send))
        watcher = asyncio.create_task(self.listen_for_disconnect(receive))
        try:
            done, _ = await asyncio.wait(
                {producer, watcher}, return_when=asyncio.FIRST_COMPLETED
            )
            if watcher in done and not producer.done():
                producer.cancel()
            try:
                await producer
            except asyncio.CancelledError:
                if watcher not in done:
                    raise  # Preserve server shutdown/task cancellation.
            except OSError:
                pass
        finally:
            for task in (producer, watcher):
                if not task.done():
                    task.cancel()
            with anyio.move_on_after(3, shield=True):
                await asyncio.gather(producer, watcher, return_exceptions=True)
                close = getattr(self.body_iterator, "aclose", None)
                if close:
                    await close()
        if self.background is not None:
            await self.background()
