"""Strict client for the actual department API. No implicit transport or fallback."""

import asyncio
import hashlib
import ipaddress
import json
import math
import re
from collections.abc import Mapping
from email.message import Message
from typing import Any

import httpx2 as httpx
from pydantic import ValidationError

from govai_mcp.adapters.department.base import DepartmentError
from govai_mcp.adapters.department.cache import TtlCache
from govai_mcp.adapters.department.pins import (
    MAX_JSON_BYTES,
    DocumentPin,
    load_document_pins,
    unique_object,
)
from govai_mcp.adapters.department.responses import (
    DepartmentCatalogResponse,
    DepartmentFormResponse,
    DepartmentRequirementsResponse,
)
from govai_mcp.models.department import (
    ID_PATTERN,
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_BYTES_LIMIT,
    ApplicationForm,
    DocumentRequirements,
    FormDocument,
    FormField,
    RequiredDocument,
    ServiceCatalog,
    StrictModel,
)

__all__ = [
    "DepartmentCatalogResponse",
    "DepartmentFormResponse",
    "DepartmentRequirementsResponse",
    "DocumentPin",
    "HttpDepartmentAdapter",
    "MAX_JSON_BYTES",
    "load_document_pins",
    "unique_object",
    "validate_base_url",
]


def validate_base_url(value: str, internal_hosts=()) -> str:
    """Accept a configured origin only; plaintext is limited to loopback or listed internal hosts."""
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
        if not loopback and url.host.lower() not in internal_hosts:
            raise ValueError(
                "Plain HTTP is allowed only for loopback or configured internal hosts"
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
        internal_hosts=(),
        max_document_bytes=MAX_DOCUMENT_BYTES,
        cache_seconds=0,
        synthetic=True,
    ):
        """Require an explicit transport and keep PDF checks isolated by form/version."""
        origin = validate_base_url(base_url, internal_hosts)
        if transport is None:
            raise ValueError("An explicit department transport is required")
        if not 0 < timeout_seconds <= 5 or not math.isfinite(timeout_seconds):
            raise ValueError(
                "Department timeout must be positive and at most five seconds"
            )
        if not 1024 <= max_document_bytes <= MAX_DOCUMENT_BYTES_LIMIT:
            raise ValueError("Department document size limit is out of range")
        self._timeout = timeout_seconds
        self._max_document_bytes = max_document_bytes
        self._synthetic = synthetic
        self._cache = TtlCache(cache_seconds)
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
        limit = self._max_document_bytes if pdf else MAX_JSON_BYTES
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
            obj = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object)
            return model.model_validate(obj)
        except (ValueError, UnicodeError, RecursionError, ValidationError):
            raise DepartmentError("invalid_department_response") from None

    async def get_catalogue(self):
        """Return the validated catalogue response, from the cache when fresh."""

        # Use the cached response when one is still fresh
        key = ("services",)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        # Fetch the catalogue
        result = await self._get_json("services", DepartmentCatalogResponse)

        # Reject duplicate services and conflicting versions before caching
        if len({item.service_id for item in result.services}) != len(result.services):
            raise DepartmentError("invalid_department_response")
        versions = {}
        for item in result.services:
            if item.form_id in versions and versions[item.form_id] != item.form_version:
                raise DepartmentError("invalid_department_response")
            versions[item.form_id] = item.form_version

        # Cache only the validated response
        self._cache.put(key, result)

        return result

    async def list_services(self) -> ServiceCatalog:
        """Build the catalogue result with the current synthetic flag."""

        # Read the catalogue, from the cache when fresh
        result = await self.get_catalogue()
        return ServiceCatalog(
            data_source="department_http",
            synthetic=self._synthetic,
            services=result.services,
        )

    async def _get_form_definition(self, form_id: str) -> DepartmentFormResponse:
        """Allow only catalogue-listed forms with matching identifiers and versions."""
        self._check_form_id(form_id)
        # The model selects an ID, never a URL or an arbitrary backend path.
        catalogue = await self.get_catalogue()
        versions = {item.form_id: item.form_version for item in catalogue.services}
        if form_id not in versions:
            raise DepartmentError("form_not_found")
        # A new catalogue version gives a new cache key.
        key = ("form", form_id, versions[form_id])
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        form = await self._get_json(f"forms/{form_id}", DepartmentFormResponse)
        if form.form_id != form_id or form.version != versions[form_id]:
            raise DepartmentError("invalid_department_response")
        self._cache.put(key, form)
        return form

    async def get_form(self, form_id: str) -> ApplicationForm:
        """Return form metadata while leaving private field-source policy unset."""
        form = await self._get_form_definition(form_id)
        return ApplicationForm(
            data_source="department_http",
            synthetic=self._synthetic,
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
        key = ("requirements", form_id, form.version)
        cached = self._cache.get(key)
        result = cached
        if result is None:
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
        # Only a fresh response is stored; a hit must not reset its expiry
        if cached is None:
            self._cache.put(key, result)
        # The API's required_documents list defines required items; no optional
        # flag exists on this wire contract. Preserve canonical lowercase codes.
        return DocumentRequirements(
            data_source="department_http",
            synthetic=self._synthetic,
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
                synthetic=self._synthetic,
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
