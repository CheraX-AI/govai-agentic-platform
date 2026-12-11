"""Development HTTP responses only: no listening socket or department service."""
from pathlib import Path

import httpx2 as httpx

from department import FormDefinition


class MockDepartmentHTTP:
    def __init__(self, fixture: Path | None = None, document: Path | None = None):
        source = fixture or Path(__file__).with_name("mock_department.json")
        self.form = FormDefinition.model_validate_json(source.read_bytes())
        self.document = document or Path(__file__).parent / "fixtures" / self.form.form_document.filename
        self.requests: list[tuple[str, str]] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        if request.method != "GET":
            return httpx.Response(405, json={"code": "method_not_allowed"})
        if request.url.query:
            return httpx.Response(400, json={"code": "invalid_request"})
        form = self.form.model_dump(mode="json")
        prefix = "/forms/" + form["form_id"]
        if request.url.path == "/services":
            return httpx.Response(200, json={"services": [{
                "service_id": form["form_id"], "form_id": form["form_id"],
                "form_version": form["version"], "title": form["title"],
            }]})
        if request.url.path == prefix:
            return httpx.Response(200, json={key: form[key] for key in (
                "form_id", "version", "title", "fields", "form_document",
            )})
        if request.url.path == prefix + "/requirements":
            return httpx.Response(200, json={key: form[key] for key in (
                "form_id", "version", "required_documents",
            )})
        if request.url.path == prefix + "/document":
            return httpx.Response(200, content=self.document.read_bytes(),
                                  headers={"Content-Type": "application/pdf"})
        return httpx.Response(404, json={"code": "form_not_found"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)
