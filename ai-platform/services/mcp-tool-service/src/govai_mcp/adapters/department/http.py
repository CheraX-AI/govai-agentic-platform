"""Strict client for the actual department API. No implicit transport or fallback."""

import asyncio
import hashlib
import ipaddress
import json
import math
import re
from collections.abc import Mapping
from email.message import Message
from pathlib import Path
from typing import Any

import httpx2 as httpx
from pydantic import Field, ValidationError, model_validator

from govai_mcp.adapters.department.base import DepartmentError
from govai_mcp.models.department import (
    ID_PATTERN,
    MAX_DOCUMENT_BYTES,
    ApplicationForm,
    DepartmentField,
    DocumentRequirements,
    FormDocument,
    FormField,
    FormID,
    FormVersion,
    RequiredDocument,
    ServiceCatalog,
    ServiceSummary,
    StrictModel,
)

MAX_JSON_BYTES = 65536


class DepartmentCatalogResponse(StrictModel):
    """Validate the department catalogue before any form lookup."""

    services: list[ServiceSummary] = Field(max_length=50)


class DepartmentFormResponse(StrictModel):
    """Validate the wire schema without inventing profile-source policy."""

    form_id: FormID
    version: FormVersion
    title: str = Field(min_length=1, max_length=160)
    fields: list[DepartmentField] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique_fields(self) -> "DepartmentFormResponse":
        names = [item.name for item in self.fields]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate form fields")
        return self


class DepartmentRequiredDocument(StrictModel):
    """Represent one item in the backend required-document list."""

    document_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    title: str = Field(min_length=1, max_length=160)


class DepartmentRequirementsResponse(StrictModel):
    """Preserve typed rules for comparison with the matching form schema."""

    form_id: FormID
    version: FormVersion
    required_documents: list[DepartmentRequiredDocument] = Field(max_length=16)
    validation_rules: list[DepartmentField] = Field(min_length=1, max_length=32)


class DocumentPin(StrictModel):
    """Bind reviewed PDF bytes and filename to a particular form version."""

    form_id: FormID
    version: FormVersion
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pdf$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReviewedPins(StrictModel):
    """Describe an operator-reviewed pin file and its source commit."""

    source_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    documents: list[DocumentPin] = Field(min_length=1, max_length=100)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys instead of silently keeping the last value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def load_document_pins(path: Path) -> dict[tuple[str, str], DocumentPin]:
    """Read bounded operator configuration; tool arguments cannot supply this path."""
    with path.open("rb") as file:
        raw = file.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Document pin configuration is too large")
    config = ReviewedPins.model_validate(
        json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    )
    pins = {(pin.form_id, pin.version): pin for pin in config.documents}
    if len(pins) != len(config.documents):
        raise ValueError("Duplicate form/version pins")
    return pins


def validate_base_url(value: str) -> str:
    """Accept a configured origin only; plaintext is limited to loopback development."""
    if (
        not isinstance(value, str)
        or len(value) > 2048
        or any(c.isspace() for c in value)
    ):
        raise ValueError("Department base URL is invalid")
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        raise ValueError("Department base URL is invalid") from None
    if (
        not url.host
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or url.scheme not in ("https", "http")
    ):
        raise ValueError(
            "Department base URL must be an HTTP(S) origin without credentials, path or query"
        )
    if url.scheme == "http":
        try:
            loopback = ipaddress.ip_address(url.host).is_loopback
        except ValueError:
            loopback = url.host == "localhost"
        if not loopback:
            raise ValueError(
                "Plain HTTP is allowed only for explicitly configured loopback development"
            )
    return str(url).rstrip("/") + "/"


class HttpDepartmentAdapter:
    """Call the department API with bounded requests and no fixture fallback."""

    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport,
        timeout_seconds: float = 2.0,
        document_pins: Mapping[tuple[str, str], DocumentPin] | None = None,
        require_reviewed_pins: bool = False,
    ):
        """Require an explicit transport and keep PDF checks isolated by form/version."""
        origin = validate_base_url(base_url)
        if transport is None:
            raise ValueError("An explicit department transport is required")
        if not 0 < timeout_seconds <= 5 or not math.isfinite(timeout_seconds):
            raise ValueError(
                "Department timeout must be positive and at most five seconds"
            )
        self._timeout = timeout_seconds
        self._pins = dict(document_pins or {})
        self._require_pins = require_reviewed_pins
        self._observed_hashes: dict[tuple[str, str], str] = {}
        self._client = httpx.AsyncClient(
            base_url=origin,
            transport=transport,
            timeout=timeout_seconds,
            trust_env=False,
            follow_redirects=False,
            headers={"Accept-Encoding": "identity"},
        )

    async def __aenter__(self) -> "HttpDepartmentAdapter":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Release pooled connections when the MCP lifespan or caller ends."""
        await self._client.aclose()

    @staticmethod
    def _check_form_id(form_id: str) -> None:
        """Reject unsafe path components before constructing any request URL."""
        if not isinstance(form_id, str) or re.fullmatch(ID_PATTERN, form_id) is None:
            raise DepartmentError("form_not_found")

    async def _get(
        self, path: str, *, pdf: bool = False, with_headers: bool = False
    ) -> Any:
        """Fetch bounded bytes and map failures without exposing backend error bodies."""
        limit = MAX_DOCUMENT_BYTES if pdf else MAX_JSON_BYTES
        too_large = (
            "form_document_too_large" if pdf else "department_response_too_large"
        )
        invalid = "invalid_form_document" if pdf else "invalid_department_response"
        try:
            async with asyncio.timeout(self._timeout):
                async with self._client.stream(
                    "GET",
                    path,
                    headers={
                        "Accept": "application/pdf" if pdf else "application/json",
                    },
                ) as response:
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
                    media = (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                    )
                    if media != ("application/pdf" if pdf else "application/json"):
                        raise DepartmentError(invalid)
                    if (
                        response.headers.get("content-encoding", "identity").lower()
                        != "identity"
                    ):
                        raise DepartmentError(invalid)
                    length = response.headers.get("content-length")
                    if length is not None:
                        if not length.isascii() or not length.isdigit():
                            raise DepartmentError(invalid)
                        if int(length) > limit:
                            raise DepartmentError(too_large)
                    # Content-Length is only a hint; enforce the limit while streaming too.
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=4096):
                        body.extend(chunk)
                        if len(body) > limit:
                            raise DepartmentError(too_large)
                    if length is not None and len(body) != int(length):
                        raise DepartmentError(invalid)
                    return (
                        (bytes(body), dict(response.headers))
                        if with_headers
                        else bytes(body)
                    )
        except DepartmentError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise DepartmentError("department_timeout") from None
        except httpx.RequestError:
            raise DepartmentError("department_unavailable") from None

    async def _get_json(self, path: str, model: type[StrictModel]) -> Any:
        """Parse strict JSON before constructing the expected response model."""
        payload = await self._get(path)
        try:
            obj = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object)
            return model.model_validate(obj)
        except (ValueError, UnicodeError, RecursionError, ValidationError):
            raise DepartmentError("invalid_department_response") from None

    async def list_services(self) -> ServiceCatalog:
        """Reject duplicate services and conflicting current versions for one form."""
        result = await self._get_json("services", DepartmentCatalogResponse)
        if len({item.service_id for item in result.services}) != len(result.services):
            raise DepartmentError("invalid_department_response")
        versions = {}
        for item in result.services:
            if item.form_id in versions and versions[item.form_id] != item.form_version:
                raise DepartmentError("invalid_department_response")
            versions[item.form_id] = item.form_version
        return ServiceCatalog(data_source="department_http", services=result.services)

    async def _get_form_definition(self, form_id: str) -> DepartmentFormResponse:
        """Allow only catalogue-listed forms with matching identifiers and versions."""
        self._check_form_id(form_id)
        # The model selects an ID, never a URL or an arbitrary backend path.
        catalogue = await self.list_services()
        versions = {item.form_id: item.form_version for item in catalogue.services}
        if form_id not in versions:
            raise DepartmentError("form_not_found")
        form = await self._get_json(f"forms/{form_id}", DepartmentFormResponse)
        if form.form_id != form_id or form.version != versions[form_id]:
            raise DepartmentError("invalid_department_response")
        return form

    async def get_form(self, form_id: str) -> ApplicationForm:
        """Return form metadata while leaving private field-source policy unset."""
        form = await self._get_form_definition(form_id)
        return ApplicationForm(
            data_source="department_http",
            form_id=form.form_id,
            version=form.version,
            title=form.title,
            fields=[
                FormField.model_validate(item.model_dump()) for item in form.fields
            ],
        )

    async def get_requirements(self, form_id: str) -> DocumentRequirements:
        """Keep rules only when they describe the exact returned form version."""
        form = await self._get_form_definition(form_id)
        result = await self._get_json(
            f"forms/{form_id}/requirements", DepartmentRequirementsResponse
        )
        if result.form_id != form_id or result.version != form.version:
            raise DepartmentError("invalid_department_response")
        types = [item.document_type for item in result.required_documents]
        if len(types) != len(set(types)):
            raise DepartmentError("invalid_department_response")
        rules = {item.name: item.model_dump() for item in result.validation_rules}
        fields = {item.name: item.model_dump() for item in form.fields}
        if len(rules) != len(result.validation_rules) or rules != fields:
            raise DepartmentError("invalid_department_response")
        # The API's required_documents list defines required items; no optional
        # flag exists on this wire contract. Preserve canonical lowercase codes.
        return DocumentRequirements(
            data_source="department_http",
            form_id=form_id,
            version=form.version,
            validation_rules=result.validation_rules,
            required_documents=[
                RequiredDocument(
                    document_type=item.document_type, title=item.title, required=True
                )
                for item in result.required_documents
            ],
        )

    async def _document(
        self, form_id: str, version: str | None = None
    ) -> tuple[FormDocument, bytes]:
        """Validate downloaded PDF bytes against version, filename and hash policy."""
        form = await self._get_form_definition(form_id)
        if version is not None and form.version != version:
            raise DepartmentError("form_document_version_mismatch")
        key = (form.form_id, form.version)
        pin = self._pins.get(key)
        if self._require_pins and pin is None:
            raise DepartmentError("form_document_unavailable")
        payload, headers = await self._get(
            f"forms/{form_id}/document", pdf=True, with_headers=True
        )
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
            raise DepartmentError("invalid_form_document")
        # Attachment metadata is validated, never used as a local filesystem path.
        disposition = Message()
        disposition["Content-Disposition"] = headers.get("content-disposition", "")
        filename = disposition.get_filename()
        if disposition.get_content_disposition() != "attachment" or not filename:
            raise DepartmentError("invalid_form_document")
        digest = hashlib.sha256(payload).hexdigest()
        if pin is not None and (digest != pin.sha256 or filename != pin.filename):
            raise DepartmentError("form_document_version_mismatch")
        # First-observed consistency is weaker than a reviewed expected-hash pin.
        previous = self._observed_hashes.get(key)
        if previous is not None and digest != previous:
            raise DepartmentError("form_document_version_mismatch")
        try:
            metadata = FormDocument(
                data_source="department_http",
                form_id=form.form_id,
                version=form.version,
                filename=filename,
                media_type="application/pdf",
                resource_uri=f"govai-department://forms/{form.form_id}/{form.version}/document",
                size_bytes=len(payload),
                sha256=digest,
                hash_verification="reviewed_pin"
                if pin is not None
                else "calculated_only",
            )
        except ValueError:
            raise DepartmentError("invalid_form_document") from None
        self._observed_hashes[key] = digest
        return metadata, payload

    async def get_form_document(self, form_id: str) -> FormDocument:
        """Return verified document metadata without persisting the PDF locally."""
        metadata, _ = await self._document(form_id)
        return metadata

    async def read_form_document(
        self, form_id: str, *, version: str | None = None
    ) -> bytes:
        """Serve bytes only for the requested current version of a listed form."""
        _, payload = await self._document(form_id, version)
        return payload
