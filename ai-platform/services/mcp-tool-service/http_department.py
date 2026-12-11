"""Bounded department HTTP client for the proposed single-form demo contract.

Requires an explicit transport: tests supply MockTransport. No implicit network
transport, environment proxy, redirect, retry or local-fixture fallback is used.
The live service connection/authentication contract remains a later integration.
"""
import asyncio
import hashlib
import ipaddress
import json
import math
from typing import Any

import httpx2 as httpx
from pydantic import Field, ValidationError, model_validator

from department import (
    MAX_DOCUMENT_BYTES, ApplicationForm, DepartmentError, DocumentRequirements,
    FormDocument, FormDocumentReference, FormField, RequiredDocument,
    ServiceCatalog, ServiceSummary, StrictModel,
)

FORM_ID = "demo_tin_registration"
FORM_VERSION = "1.0"
MAX_JSON_BYTES = 65536


class DepartmentCatalogResponse(StrictModel):
    services: list[ServiceSummary] = Field(max_length=50)


class DepartmentFormResponse(StrictModel):
    form_id: str
    version: str
    title: str = Field(min_length=1, max_length=160)
    fields: list[FormField] = Field(min_length=1, max_length=32)
    form_document: FormDocumentReference

    @model_validator(mode="after")
    def unique_fields(self) -> "DepartmentFormResponse":
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate department field")
        return self


class DepartmentRequirementsResponse(StrictModel):
    form_id: str
    version: str
    required_documents: list[RequiredDocument] = Field(min_length=1, max_length=16)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def validate_base_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() for c in value):
        raise ValueError("Department base URL is invalid")
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        raise ValueError("Department base URL is invalid") from None
    if (not url.host or url.username or url.password or url.query or url.fragment
            or url.path not in ("", "/") or url.scheme not in ("https", "http")):
        raise ValueError("Department base URL must be an HTTP(S) origin without credentials, path or query")
    if url.scheme == "http":
        try:
            loopback = ipaddress.ip_address(url.host).is_loopback
        except ValueError:
            loopback = url.host == "localhost"
        if not loopback:
            raise ValueError("Plain HTTP is allowed only for explicitly configured loopback development")
    return str(url).rstrip("/") + "/"


class HttpDepartmentAdapter:
    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport,
                 timeout_seconds: float = 2.0):
        origin = validate_base_url(base_url)
        if transport is None:
            raise ValueError("An explicit department transport is required")
        if not 0 < timeout_seconds <= 5 or not math.isfinite(timeout_seconds):
            raise ValueError("Department timeout must be positive and at most five seconds")
        self._timeout = timeout_seconds
        self._document_hash: str | None = None
        self._client = httpx.AsyncClient(
            base_url=origin, transport=transport, timeout=timeout_seconds,
            trust_env=False, follow_redirects=False,
            headers={"Accept-Encoding": "identity"},
        )

    async def __aenter__(self) -> "HttpDepartmentAdapter":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _check_form_id(form_id: str) -> None:
        if form_id != FORM_ID:
            raise DepartmentError("form_not_found")

    @staticmethod
    def _check_version(form_id: str, version: str) -> None:
        if form_id != FORM_ID or version != FORM_VERSION:
            raise DepartmentError("invalid_department_response")

    async def _get(self, path: str, *, pdf: bool = False) -> bytes:
        limit = MAX_DOCUMENT_BYTES if pdf else MAX_JSON_BYTES
        too_large = "form_document_too_large" if pdf else "department_response_too_large"
        invalid = "invalid_form_document" if pdf else "invalid_department_response"
        try:
            async with asyncio.timeout(self._timeout):
                async with self._client.stream("GET", path, headers={
                    "Accept": "application/pdf" if pdf else "application/json",
                }) as response:
                    status = response.status_code
                    if status == 404:
                        raise DepartmentError("form_not_found")
                    if status in (401, 403):
                        raise DepartmentError("department_access_denied")
                    if status == 429:
                        raise DepartmentError("department_rate_limited")
                    if 300 <= status < 400:
                        raise DepartmentError("department_redirect_refused")
                    if status >= 500:
                        raise DepartmentError("department_unavailable")
                    if status != 200:
                        raise DepartmentError("invalid_department_response")
                    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if media != ("application/pdf" if pdf else "application/json"):
                        raise DepartmentError(invalid)
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise DepartmentError(invalid)
                    length = response.headers.get("content-length")
                    if length is not None:
                        if not length.isascii() or not length.isdigit():
                            raise DepartmentError(invalid)
                        if int(length) > limit:
                            raise DepartmentError(too_large)
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=4096):
                        body.extend(chunk)
                        if len(body) > limit:
                            raise DepartmentError(too_large)
                    if length is not None and len(body) != int(length):
                        raise DepartmentError(invalid)
                    return bytes(body)
        except DepartmentError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise DepartmentError("department_timeout") from None
        except httpx.RequestError:
            raise DepartmentError("department_unavailable") from None

    async def _get_json(self, path: str, model: type[StrictModel]) -> Any:
        payload = await self._get(path)
        try:
            obj = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object)
            return model.model_validate(obj)
        except (ValueError, UnicodeError, RecursionError, ValidationError):
            raise DepartmentError("invalid_department_response") from None

    async def list_services(self) -> ServiceCatalog:
        result = await self._get_json("services", DepartmentCatalogResponse)
        for item in result.services:
            self._check_version(item.form_id, item.form_version)
            if item.service_id != FORM_ID or not 1 <= len(item.title) <= 160:
                raise DepartmentError("invalid_department_response")
        if len({item.service_id for item in result.services}) != len(result.services):
            raise DepartmentError("invalid_department_response")
        return ServiceCatalog(data_source="department_http", services=result.services)

    async def _get_form_definition(self, form_id: str) -> DepartmentFormResponse:
        self._check_form_id(form_id)
        result = await self._get_json(f"forms/{FORM_ID}", DepartmentFormResponse)
        self._check_version(result.form_id, result.version)
        digest = result.form_document.sha256
        if self._document_hash is not None and digest != self._document_hash:
            raise DepartmentError("form_document_version_mismatch")
        self._document_hash = digest
        return result

    async def get_form(self, form_id: str) -> ApplicationForm:
        form = await self._get_form_definition(form_id)
        return ApplicationForm(data_source="department_http", form_id=form.form_id,
                               version=form.version, title=form.title, fields=form.fields)

    async def get_requirements(self, form_id: str) -> DocumentRequirements:
        self._check_form_id(form_id)
        result = await self._get_json(f"forms/{FORM_ID}/requirements", DepartmentRequirementsResponse)
        self._check_version(result.form_id, result.version)
        if len(result.required_documents) != 1 or not result.required_documents[0].required:
            raise DepartmentError("invalid_department_response")
        return DocumentRequirements(data_source="department_http", form_id=result.form_id,
                                    version=result.version, required_documents=result.required_documents)

    async def _document(self, form_id: str) -> tuple[DepartmentFormResponse, bytes]:
        form = await self._get_form_definition(form_id)
        payload = await self._get(f"forms/{FORM_ID}/document", pdf=True)
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
            raise DepartmentError("invalid_form_document")
        if hashlib.sha256(payload).hexdigest() != form.form_document.sha256:
            raise DepartmentError("form_document_version_mismatch")
        return form, payload

    async def get_form_document(self, form_id: str) -> FormDocument:
        form, payload = await self._document(form_id)
        return FormDocument(data_source="department_http", form_id=form.form_id,
            version=form.version, filename=form.form_document.filename,
            media_type="application/pdf", size_bytes=len(payload), sha256=form.form_document.sha256)

    async def read_form_document(self, form_id: str) -> bytes:
        _, payload = await self._document(form_id)
        return payload
