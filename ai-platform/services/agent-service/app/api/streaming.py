"""Version 1 bounded NDJSON transport. Only provisional text leaves the graph."""
import asyncio
import json

import anyio
from fastapi.responses import StreamingResponse

from langchain_core.messages import HumanMessage
from app.api.schemas import to_chat_response
from app.graph.constants import FAILURE_UNAVAILABLE

STREAM_MEDIA = "application/x-ndjson"

def stream_answer(graph, body, metadata):
    def frame(kind, **values):
        return json.dumps({"v": 1, "type": kind, **values}, ensure_ascii=False) + "\n"

    text = ""
    count = 0
    try:
        final = None
        for mode, data in graph.stream(
            {"messages": [HumanMessage(content=body.message)]},
            config={"metadata": metadata, "configurable": {"govai_stream": True}},
            stream_mode=["custom", "updates"],
        ):
            if mode == "custom":
                if not isinstance(data, str) or not data:
                    raise ValueError("Invalid text event")
                text += data
                count += 1
                if len(text.encode("utf-8")) > 32768 or count > 2047:
                    raise ValueError("Stream limit")
                yield frame("text", text=data)
            elif mode == "updates":
                for update in data.values():
                    if not isinstance(update, dict) or update.get("failure") == FAILURE_UNAVAILABLE:
                        raise ValueError("No completed answer")
                    if update.get("messages"):
                        final = to_chat_response(update["messages"][-1].content, body.conversation_id)
        if final is None or len(final.answer.encode("utf-8")) > 32768 or (text and final.answer != text):
            raise ValueError("Invalid completed answer")
        yield frame("complete", reply=final.model_dump(exclude_none=True))
    except Exception:
        # Never serialize private exception details, graph state, sources or prompts.
        yield frame("error")


async def astream_answer(graph, body, metadata):
    """Cancellation-aware graph consumption, without changing the v1 wire contract."""
    iterator = graph.astream(
        {"messages": [HumanMessage(content=body.message)]},
        config={"metadata": metadata, "configurable": {"govai_stream": True}},
        stream_mode=["custom", "updates"],
    )
    def frame(kind, **values):
        return json.dumps({"v": 1, "type": kind, **values}, ensure_ascii=False) + "\n"
    text, count, final = "", 0, None
    try:
        async for mode, data in iterator:
            if mode == "custom":
                if not isinstance(data, str) or not data:
                    raise ValueError("Invalid text event")
                text += data
                count += 1
                if len(text.encode("utf-8")) > 32768 or count > 2047:
                    raise ValueError("Stream limit")
                yield frame("text", text=data)
            elif mode == "updates":
                for update in data.values():
                    if not isinstance(update, dict) or update.get("failure") == FAILURE_UNAVAILABLE:
                        raise ValueError("No completed answer")
                    if update.get("messages"):
                        final = to_chat_response(update["messages"][-1].content, body.conversation_id)
        if final is None or len(final.answer.encode("utf-8")) > 32768 or (text and final.answer != text):
            raise ValueError("Invalid completed answer")
        yield frame("complete", reply=final.model_dump(exclude_none=True))
    except Exception:
        yield frame("error")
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
            done, _ = await asyncio.wait({producer, watcher}, return_when=asyncio.FIRST_COMPLETED)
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
