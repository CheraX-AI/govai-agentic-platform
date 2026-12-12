"""Configure required connections to Member 4's actual running Go service."""

import os
from pathlib import Path

import httpx2 as httpx
import pytest

from govai_mcp.adapters.department.http import (
    DepartmentCatalogResponse,
    HttpDepartmentAdapter,
    load_document_pins,
    validate_base_url,
)


@pytest.fixture(scope="session")
def department_base_url():
    return validate_base_url(
        os.environ.get("GOVAI_DEPARTMENT_LIVE_URL", "http://127.0.0.1:5004")
    )


@pytest.fixture(scope="session")
def department_ready(department_base_url):
    """Fail instead of skipping or inventing data if the actual backend is absent."""
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
            response = client.get(department_base_url + "services")
        response.raise_for_status()
        catalogue = DepartmentCatalogResponse.model_validate(response.json())
        if not catalogue.services:
            raise ValueError("Empty service catalogue")
    except (httpx.HTTPError, ValueError):
        pytest.fail(
            "Actual department service required. Start Member 4's Go API or run "
            "scripts/run_department_checks.py --source-dir <reviewed Go source folder>. "
            "No mock fallback or skipped backend checks are available.",
            pytrace=False,
        )
    return department_base_url


@pytest.fixture
def actual_adapter(department_ready):
    """Create only real network transports; no injectable response or fake identity."""
    pins_file = (
        Path(__file__).resolve().parents[1] / "reference/department-document-pins.json"
    )

    def factory(*, timeout_seconds=2.0, pins=None):
        configured_pins = load_document_pins(pins_file) if pins is None else pins
        return HttpDepartmentAdapter(
            department_ready,
            transport=httpx.AsyncHTTPTransport(retries=0),
            timeout_seconds=timeout_seconds,
            document_pins=configured_pins,
            require_reviewed_pins=True,
        )

    return factory
