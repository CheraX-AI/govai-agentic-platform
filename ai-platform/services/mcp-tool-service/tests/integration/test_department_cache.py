"""Count real network requests to show the department cache skips repeats but never the PDF."""

import asyncio
from pathlib import Path

import httpx2 as httpx
import pytest

from govai_mcp.adapters.department.http import HttpDepartmentAdapter, load_document_pins

pytestmark = pytest.mark.usefixtures("department_ready")

FORM_ID = "demo_tin_registration"
PINS_FILE = (
    Path(__file__).resolve().parents[2] / "reference/department-document-pins.json"
)


class CountingTransport(httpx.AsyncHTTPTransport):
    """A real network transport that counts requests by path before sending them."""

    def __init__(self):
        super().__init__(retries=0)
        self.paths = []

    async def handle_async_request(self, request):
        self.paths.append(request.url.path)
        return await super().handle_async_request(request)


def counted_adapter(base_url, cache_seconds):
    transport = CountingTransport()
    adapter = HttpDepartmentAdapter(
        base_url,
        transport=transport,
        document_pins=load_document_pins(PINS_FILE),
        require_reviewed_pins=True,
        cache_seconds=cache_seconds,
    )
    return adapter, transport


def test_cached_form_reads_make_each_request_once(department_ready):
    async def scenario():
        adapter, transport = counted_adapter(department_ready, 30)
        async with adapter:
            await adapter.get_form(FORM_ID)
            await adapter.get_form(FORM_ID)
        assert len(transport.paths) == 2
        assert transport.paths[0].endswith("/services")
        assert transport.paths[1].endswith(f"/forms/{FORM_ID}")

    asyncio.run(scenario())


def test_pdf_is_downloaded_every_time_even_with_cache(department_ready):
    async def scenario():
        adapter, transport = counted_adapter(department_ready, 30)
        async with adapter:
            await adapter.get_form_document(FORM_ID)
            await adapter.get_form_document(FORM_ID)
        downloads = [path for path in transport.paths if path.endswith("/document")]
        assert len(downloads) == 2

    asyncio.run(scenario())


def test_zero_cache_seconds_repeats_every_request(department_ready):
    async def scenario():
        adapter, transport = counted_adapter(department_ready, 0)
        async with adapter:
            await adapter.get_form(FORM_ID)
            await adapter.get_form(FORM_ID)
        assert len(transport.paths) == 4

    asyncio.run(scenario())


def test_cache_hits_do_not_extend_the_requirements_expiry(department_ready):
    async def scenario():
        adapter, transport = counted_adapter(department_ready, 1)
        async with adapter:
            await adapter.get_requirements(FORM_ID)
            await adapter.get_requirements(FORM_ID)
            first = [p for p in transport.paths if p.endswith("/requirements")]
            await asyncio.sleep(1.1)
            await adapter.get_requirements(FORM_ID)
        second = [p for p in transport.paths if p.endswith("/requirements")]
        assert len(first) == 1
        assert len(second) == 2

    asyncio.run(scenario())
