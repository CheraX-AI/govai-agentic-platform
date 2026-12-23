"""Real stdio MCP -> HTTP -> running Go department check. No MockTransport."""

import argparse
import asyncio
import base64
import hashlib
import os
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

import govai_mcp


async def check(base_url: str, pins_file: Path):
    """Launch a real MCP subprocess and verify its actual HTTP-backed tool results."""
    env = dict(os.environ)
    env.update(
        {
            "GOVAI_MCP_MODE": "department-http",
            "GOVAI_DEPARTMENT_BASE_URL": base_url,
            "GOVAI_DEPARTMENT_PINS_FILE": str(pins_file.resolve()),
        }
    )
    # Ensure the child tests the same installed package/source revision as this script.
    parent = str(Path(govai_mcp.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = parent + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    params = StdioServerParameters(
        command=sys.executable, args=["-B", "-m", "govai_mcp"], env=env
    )
    async with asyncio.timeout(45):
        async with Client(params) as client:
            expected = {
                "list_department_services",
                "get_application_form",
                "get_required_documents",
                "get_form_document",
            }
            if {item.name for item in (await client.list_tools()).tools} != expected:
                raise RuntimeError("Unexpected tools")
            catalogue = await client.call_tool("list_department_services", {})
            if catalogue.is_error or not catalogue.structured_content.get("services"):
                raise RuntimeError("Live catalogue unavailable")
            service = catalogue.structured_content["services"][0]
            form_id = service["form_id"]
            print(
                "PASS: real MCP stdio client discovered four tools and read the Go service catalogue"
            )
            replies = {}
            for name in [
                "get_application_form",
                "get_required_documents",
                "get_form_document",
            ]:
                reply = await client.call_tool(name, {"form_id": form_id})
                if (
                    reply.is_error
                    or reply.structured_content.get("data_source") != "department_http"
                ):
                    raise RuntimeError("Live tool operation failed")
                replies[name] = reply.structured_content
                if reply.structured_content["version"] != service["form_version"]:
                    raise RuntimeError("Version mismatch")
                print(
                    "PASS: " + name + " read the actual running Go department service"
                )
            form = replies["get_application_form"]
            requirements = replies["get_required_documents"]
            if form["fields"] != requirements["validation_rules"]:
                raise RuntimeError("Validation rules lost or mismatched")
            print("PASS: matching form/version and field validation rules preserved")
            metadata = replies["get_form_document"]
            contents = (await client.read_resource(metadata["resource_uri"])).contents
            payload = base64.b64decode(contents[0].blob, validate=True)
            if (
                len(payload) != metadata["size_bytes"]
                or hashlib.sha256(payload).hexdigest() != metadata["sha256"]
                or metadata["hash_verification"] != "reviewed_pin"
            ):
                raise RuntimeError("Live PDF integrity check failed")
            print(
                "PASS: MCP PDF resource matches downloaded bytes and reviewed source hash pin"
            )
            for args, code in [
                ({"form_id": "../private"}, "invalid_arguments"),
                ({"form_id": "not_listed_form"}, "form_not_found"),
            ]:
                reply = await client.call_tool("get_application_form", args)
                if (
                    not reply.is_error
                    or reply.structured_content["error"]["code"] != code
                ):
                    raise RuntimeError("Invalid/unknown form was not rejected")
            print("PASS: unsafe tool arguments and unknown catalogue IDs rejected")
    print(
        "PASS: real Go service integration complete; no mocks, LLM calls, citizen data or draft writes"
    )


def main():
    """Read operator options without changing the running Go department service."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5004")
    parser.add_argument(
        "--pins-file",
        type=Path,
        default=Path(__file__).resolve().parent.parent
        / "reference/department-document-pins.json",
    )
    args = parser.parse_args()
    try:
        asyncio.run(check(args.base_url, args.pins_file))
    except Exception:
        print(
            "FAIL: live department integration. Confirm the Go service, URL, pin file and package installation.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
