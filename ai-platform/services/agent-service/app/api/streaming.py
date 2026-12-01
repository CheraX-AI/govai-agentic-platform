"""Version 1 bounded NDJSON transport. Only provisional text leaves the graph."""
import json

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
