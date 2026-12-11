"""Discover four tools and read the synthetic PDF through the official MCP client."""
import asyncio
import base64
import hashlib
import sys

from mcp import Client

from server import create_server
from department import DOCUMENT_URI


async def main():
    expected = {"list_department_services", "get_application_form", "get_required_documents", "get_form_document"}
    async with Client(create_server(mode="mock")) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        if names != expected:
            raise RuntimeError("Unexpected tool discovery result")
        print("PASS: MCP client discovered exactly four department read tools")
        for name, arguments in [
            ("list_department_services", {}),
            ("get_application_form", {"form_id": "demo_tin_registration"}),
            ("get_required_documents", {"form_id": "demo_tin_registration"}),
            ("get_form_document", {"form_id": "demo_tin_registration"}),
        ]:
            result = await client.call_tool(name, arguments)
            if result.is_error or result.structured_content.get("data_source") != "mock":
                raise RuntimeError("Mock tool call failed")
            print("PASS: " + name + " returned structured synthetic data")
        contents = (await client.read_resource(DOCUMENT_URI)).contents
        payload = base64.b64decode(contents[0].blob, validate=True)
        if (not payload.startswith(b"%PDF-") or len(payload) != result.structured_content["size_bytes"]
                or hashlib.sha256(payload).hexdigest() != result.structured_content["sha256"]):
            raise RuntimeError("Synthetic PDF integrity check failed")
        print("PASS: synthetic PDF read through MCP; document hash and size match")
    print("PASS: local MCP smoke test complete; no citizen data or external APIs used")


if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception:
        print("FAIL: MCP smoke test failed; run pytest for details", file=sys.stderr)
        sys.exit(1)
