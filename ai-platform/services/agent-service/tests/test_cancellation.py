"""GA-265 cancellation integration: synthetic data and local/fake upstreams only."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from helpers import SYNTHETIC_SOURCE, TEST_API_KEY, TEST_MODEL

from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.agents.knowledge_agent.schemas import KnowledgeSource
from app.agents.orchestrator.workflow import build_graph
from app.api.config import AgentAPISettings
from app.api.main import CHAT_PATH, create_app
from app.api.schemas import ChatRequest
from app.api.streaming import STREAM_MEDIA, astream_answer
from app.llm.provider import astream_llm
from app.tools.knowledge_rag_client import KnowledgeRagClient, RagClientSettings

TOKEN = "synthetic-service-token-0123456789abcdef"


@pytest.mark.parametrize("phase", ["retrieval", "before_token", "after_token"])
def test_asgi_disconnect_cancels_real_graph_and_provider(phase):
    async def scenario():
        entered, closed, disconnect, first = (asyncio.Event() for _ in range(4))
        calls = []

        class Rag:
            async def aretrieve(self, *args, **kwargs):
                if phase == "retrieval":
                    entered.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        closed.set()
                return [KnowledgeSource(**SYNTHETIC_SOURCE)]

        class Model:
            async def astream(self, *args, **kwargs):
                calls.append("model")
                try:
                    entered.set()
                    if phase == "after_token":
                        yield SimpleNamespace(text="Synthetic")
                        first.set()
                    await asyncio.Event().wait()
                finally:
                    closed.set()

        agent = KnowledgeAgent(SimpleNamespace(chat_model=Model()), Rag())
        app = create_app(
            graph=build_graph(agent),
            settings=AgentAPISettings(auth_mode="bearer", token=TOKEN),
        )
        raw = json.dumps({"message": "Synthetic question"}).encode()
        supplied = False
        messages = []

        async def receive():
            nonlocal supplied
            if not supplied:
                supplied = True
                return {"type": "http.request", "body": raw, "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)
            if message[
                "type"
            ] == "http.response.body" and b'"type": "text"' in message.get("body", b""):
                first.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": CHAT_PATH,
            "raw_path": CHAT_PATH.encode(),
            "query_string": b"",
            "root_path": "",
            "server": ("synthetic.test", 443),
            "client": ("127.0.0.1", 1234),
            "headers": [
                (b"content-type", b"application/json"),
                (b"accept", STREAM_MEDIA.encode()),
                (b"authorization", ("Bearer " + TOKEN).encode()),
                (b"x-govai-citizen", b"synthetic-citizen"),
            ],
        }
        async with app.router.lifespan_context(app):
            task = asyncio.create_task(app(scope, receive, send))
            await asyncio.wait_for(entered.wait(), 2)
            if phase == "after_token":
                await asyncio.wait_for(first.wait(), 2)
            disconnect.set()
            await asyncio.wait_for(task, 2)
            await asyncio.wait_for(closed.wait(), 1)
        assert not any(b'"type": "complete"' in m.get("body", b"") for m in messages)
        assert not any(b'"type": "error"' in m.get("body", b"") for m in messages)
        assert not any(b'"type": "text"' in m.get("body", b"") for m in messages)
        if phase == "retrieval":
            assert not calls

    asyncio.run(scenario())


def test_async_answer_matches_sync_policy_and_short_question_advice():
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    async def scenario():
        class Rag:
            def retrieve(self, *a, **kw):
                return [KnowledgeSource(**SYNTHETIC_SOURCE)]

            async def aretrieve(self, *a, **kw):
                return self.retrieve()

        agent = KnowledgeAgent(
            SimpleNamespace(
                chat_model=FakeListChatModel(responses=["Synthetic [1] answer"])
            ),
            Rag(),
        )
        chunks = []
        answer = await agent.aanswer("Synthetic question", on_text=chunks.append)
        assert answer.answer == "Synthetic answer" == "".join(chunks)
        frames = [
            json.loads(s)
            async for s in astream_answer(
                build_graph(agent), ChatRequest(message="x"), {}
            )
        ]
        assert frames[-1]["type"] == "complete"

    asyncio.run(scenario())


def test_async_retrieval_cancels_http_await_and_preserves_contract():
    import httpx

    async def scenario():
        entered = asyncio.Event()
        closed = asyncio.Event()

        async def handler(request):
            assert request.url.path == "/api/v1/retrieve"
            assert request.headers["X-Request-ID"] == "synthetic-request"
            assert json.loads(request.content)["question"] == "Synthetic question"
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        async with httpx.AsyncClient(
            base_url="https://synthetic.test", transport=httpx.MockTransport(handler)
        ) as http:
            settings = RagClientSettings(
                KNOWLEDGE_SERVICE_URL="https://synthetic.test",
                KNOWLEDGE_TOP_K=3,
                KNOWLEDGE_TIMEOUT_SECONDS=1,
            )
            client = KnowledgeRagClient(settings, async_http_client=http)
            task = asyncio.create_task(
                client.aretrieve("Synthetic question", request_id="synthetic-request")
            )
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert closed.is_set()

    asyncio.run(scenario())


def test_installed_openai_client_closes_local_http_stream_on_cancel():

    # Real installed SDK, local SSE server, synthetic token: never calls the LLM provider.

    from aiohttp import web
    from langchain_openai import ChatOpenAI

    async def scenario():
        closed, first = asyncio.Event(), asyncio.Event()

        async def handler(request):
            await request.read()
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            data = {
                "id": "synthetic",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": TEST_MODEL,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "Synthetic"},
                        "finish_reason": None,
                    }
                ],
            }
            await response.write(("data: " + json.dumps(data) + "\n\n").encode())
            first.set()
            for _ in range(200):
                if request.transport is None or request.transport.is_closing():
                    closed.set()
                    break
                await asyncio.sleep(0.01)
            return response

        app = web.Application()
        app.router.add_post("/v1/chat/completions", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            model = ChatOpenAI(
                model=TEST_MODEL,
                api_key=TEST_API_KEY,
                base_url=f"http://127.0.0.1:{port}/v1",
                timeout=2,
                max_retries=0,
            )
            published = []
            task = asyncio.create_task(
                astream_llm(
                    SimpleNamespace(chat_model=model),
                    [("human", "Synthetic question")],
                    published.append,
                )
            )
            await asyncio.wait_for(first.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(closed.wait(), 2)
            assert published == []
        finally:
            await runner.cleanup()

    asyncio.run(scenario())
