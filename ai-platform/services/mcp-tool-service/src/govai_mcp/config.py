"""Reads the MCP service settings from the environment once at startup."""

import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

HOST_PATTERN = (
    r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
)
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


# Errors


class ConfigError(ValueError):
    """Raised with a fixed message that never holds a token, URL or path."""


# Models


class ServiceSettings(BaseModel):
    """Validated settings for the MCP service."""

    model_config = ConfigDict(frozen=True)

    mode: str
    transport: Literal["stdio", "http"]
    base_url: str
    pins_file: Path
    ca_file: Path | None
    department_timeout_seconds: float
    tool_timeout_seconds: float
    max_document_bytes: int
    cache_seconds: int
    synthetic: bool
    internal_hosts: tuple[str, ...]
    http_host: str
    http_port: int
    allowed_hosts: tuple[str, ...]
    tool_token: SecretStr | None
    core_base_url: str | None = None
    core_ca_file: Path | None = None
    core_timeout_seconds: float = 3
    core_token: SecretStr | None = None


# Public functions


def load_settings(environ):
    """Read and validate every setting; errors never include the values."""

    # Read the values, treating blank as unset
    values = read_values(environ)

    # Check the required mode, URL and pins file
    if values.get("GOVAI_MCP_MODE") != "department-http":
        raise ConfigError(
            "set GOVAI_MCP_MODE=department-http; mock startup has been removed."
        )
    if not values.get("GOVAI_DEPARTMENT_BASE_URL") or not values.get(
        "GOVAI_DEPARTMENT_PINS_FILE"
    ):
        raise ConfigError(
            "HTTP mode requires GOVAI_DEPARTMENT_BASE_URL and GOVAI_DEPARTMENT_PINS_FILE."
        )

    # Read the transport and the bind settings
    transport = values.get("GOVAI_MCP_TRANSPORT", "stdio")
    http_host = values.get("GOVAI_MCP_HTTP_HOST", "127.0.0.1")
    allowed_hosts = split_list(values.get("GOVAI_MCP_ALLOWED_HOSTS", ""))
    for item in allowed_hosts:
        if re.fullmatch(r"^(\[[0-9a-f:]+\]|[a-z0-9.-]+):(\d{1,5}|\*)$", item) is None:
            raise ConfigError(
                "GOVAI_MCP_ALLOWED_HOSTS must be host:port or host:* entries."
            )

    # Read the numbers and flags
    timeout = read_number(
        values, "GOVAI_DEPARTMENT_TIMEOUT_SECONDS", float, "2", 0, 5, False
    )
    tool_timeout = read_number(
        values, "GOVAI_MCP_TOOL_TIMEOUT_SECONDS", float, "5", 0, 30, False
    )
    max_bytes = read_number(
        values, "GOVAI_DEPARTMENT_MAX_DOCUMENT_BYTES", int, "65536", 1024, 5242880, True
    )
    cache_seconds = read_number(
        values, "GOVAI_DEPARTMENT_CACHE_SECONDS", int, "30", 0, 3600, True
    )
    port = read_number(values, "GOVAI_MCP_HTTP_PORT", int, "8040", 1, 65535, True)
    synthetic = read_flag(values, "GOVAI_DEPARTMENT_SYNTHETIC")

    # Read the internal host names
    internal_hosts = split_list(values.get("GOVAI_DEPARTMENT_INTERNAL_HOSTS", ""))
    for host in internal_hosts:
        if re.fullmatch(HOST_PATTERN, host) is None:
            raise ConfigError(
                "GOVAI_DEPARTMENT_INTERNAL_HOSTS must be lowercase host names."
            )

    # Check the HTTP-only rules
    token = None
    if transport == "http":
        if http_host not in LOOPBACK_HOSTS and not allowed_hosts:
            raise ConfigError(
                "GOVAI_MCP_ALLOWED_HOSTS is required when binding a non-loopback host."
            )
        token = read_token(values.get("MCP_TOOL_TOKEN", ""))

    # Read the core-service settings; blank leaves the citizen tools off
    core_base_url = values.get("GOVAI_CORE_BASE_URL")
    core_token = None
    core_ca_file = None
    core_timeout = 3
    if core_base_url:
        core_token = read_token(values.get("MCP_CORE_TOKEN", ""), "MCP_CORE_TOKEN")
        core_timeout = read_number(
            values, "GOVAI_CORE_TIMEOUT_SECONDS", float, "3", 0, 5, False
        )
        if values.get("GOVAI_CORE_CA_FILE"):
            core_ca_file = Path(values["GOVAI_CORE_CA_FILE"])

    # Build the settings model and hide Pydantic's error text
    try:
        settings = ServiceSettings(
            mode="department-http",
            transport=transport,
            base_url=values["GOVAI_DEPARTMENT_BASE_URL"],
            pins_file=Path(values["GOVAI_DEPARTMENT_PINS_FILE"]),
            ca_file=Path(values["GOVAI_DEPARTMENT_CA_FILE"])
            if values.get("GOVAI_DEPARTMENT_CA_FILE")
            else None,
            department_timeout_seconds=timeout,
            tool_timeout_seconds=tool_timeout,
            max_document_bytes=max_bytes,
            cache_seconds=cache_seconds,
            synthetic=synthetic,
            internal_hosts=internal_hosts,
            http_host=http_host,
            http_port=port,
            allowed_hosts=allowed_hosts,
            tool_token=token,
            core_base_url=core_base_url,
            core_ca_file=core_ca_file,
            core_timeout_seconds=core_timeout,
            core_token=core_token,
        )

    except ValidationError:
        raise ConfigError("Invalid MCP service settings") from None

    return settings


# Helper functions


def read_values(environ):
    """Copy the settings from the environment, stripping blanks."""

    # Keep only non-blank stripped values
    values = {}
    for name, value in environ.items():
        if name.startswith(("GOVAI_", "MCP_TOOL_TOKEN", "MCP_CORE_TOKEN")):
            text = str(value).strip()
            if text:
                values[name] = text

    return values


def split_list(text):
    """Split a comma list and drop blank entries."""

    # Collect the stripped non-empty entries
    items = []
    for item in text.split(","):
        item = item.strip()
        if item:
            items.append(item)

    return tuple(items)


def read_number(values, name, kind, default, low, high, low_inclusive):
    """Read a bounded number; the error holds the name only."""

    # Convert the text, refusing non-numbers
    message = f"{name} must be {low}-{high}"
    try:
        number = kind(values.get(name, default))

    except ValueError:
        raise ConfigError(message) from None

    # Check the range
    too_low = number < low if low_inclusive else number <= low
    if too_low or number > high or not math.isfinite(number):
        raise ConfigError(message)

    return number


def read_flag(values, name):
    """Read a true or false flag, defaulting to true."""

    # Accept only true or false in any case
    text = values.get(name, "true").lower()
    if text not in ("true", "false"):
        raise ConfigError(f"{name} must be true or false")

    return text == "true"


def read_token(text, name="MCP_TOOL_TOKEN"):
    """Check the bearer token length and characters without echoing it."""

    # Require 32-8192 printable ASCII characters
    message = f"{name} must be 32-8192 printable ASCII characters."
    if not 32 <= len(text) <= 8192:
        raise ConfigError(message)
    for character in text:
        if not 33 <= ord(character) <= 126:
            raise ConfigError(message)

    return SecretStr(text)
