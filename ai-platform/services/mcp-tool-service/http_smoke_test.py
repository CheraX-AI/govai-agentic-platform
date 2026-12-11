"""Exercise all tools through the HTTP adapter and mock HTTP responses."""
import asyncio
import base64
import hashlib
import sys

from mcp import Client

from department import DOCUMENT_URI
from http_department import HttpDepartmentAdapter
from mock_http_department import MockDepartmentHTTP
from server import create_server


async def main():
    backend = MockDepartmentHTTP()
    async with HttpDepartmentAdapter("https://department.example.test", transport=backend.transport()) as adapter:
        async with Client(create_server(mode="mock", adapter=adapter)) as client:
            for name, arguments in [
                ("list_department_services", {}),
                ("get_application_form", {"form_id": "demo_tin_registration"}),
                ("get_required_documents", {"form_id": "demo_tin_registration"}),
                ("get_form_document", {"form_id": "demo_tin_registration"}),
            ]:
                result = await client.call_tool(name, arguments)
                if result.is_error or result.structured_content["data_source"] != "department_http":
                    raise RuntimeError("HTTP-adapter tool check failed")
                print("PASS: " + name + " used the HTTP adapter with mock responses")
            payload = base64.b64decode((await client.read_resource(DOCUMENT_URI)).contents[0].blob, validate=True)
            if hashlib.sha256(payload).hexdigest() != result.structured_content["sha256"]:
                raise RuntimeError("HTTP document integrity check failed")
    print("PASS: four department HTTP paths and PDF resource verified; no network sockets or citizen data used")


if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception:
        print("FAIL: HTTP-adapter smoke test failed; run pytest for details", file=sys.stderr)
        sys.exit(1)
