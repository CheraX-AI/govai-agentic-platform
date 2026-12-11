"""Discover and call all three tools using the official in-memory MCP transport."""
import asyncio
import sys

from mcp import Client

from server import create_server


async def main():
    expected = {"list_department_services", "get_application_form", "get_required_documents"}
    async with Client(create_server(mode="mock")) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        if names != expected:
            raise RuntimeError("Unexpected tool discovery result")
        print("PASS: MCP client discovered exactly three department read tools")
        for name, arguments in [
            ("list_department_services", {}),
            ("get_application_form", {"form_id": "demo_tin_registration"}),
            ("get_required_documents", {"form_id": "demo_tin_registration"}),
        ]:
            result = await client.call_tool(name, arguments)
            if result.is_error or result.structured_content.get("data_source") != "mock":
                raise RuntimeError("Mock tool call failed")
            print("PASS: " + name + " returned structured synthetic data")
    print("PASS: local MCP smoke test complete; no citizen data or external APIs used")


if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception:
        print("FAIL: MCP smoke test failed; run pytest for details", file=sys.stderr)
        sys.exit(1)
