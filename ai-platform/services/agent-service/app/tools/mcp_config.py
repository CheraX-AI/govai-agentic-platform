"""MCP tool service settings for the Application Agent, read from .env."""

import math
import os
import re
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, SecretStr

from app.memory.config import ENV_FILE

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
HOST_PATTERN = r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
DEFAULT_TIMEOUT_SECONDS = 10
MAX_TIMEOUT_SECONDS = 30
MIN_TOKEN_LENGTH, MAX_TOKEN_LENGTH = 32, 8192


# Errors

class McpToolConfigError(ValueError):
    """The MCP tool settings are invalid. The message never holds a URL or a token."""


# Models

class McpToolSettings(BaseModel):
    """Where the MCP tool service is, how to call it, and which plain-HTTP hosts are trusted."""

    model_config = ConfigDict(frozen=True)

    url: str
    token: SecretStr
    timeout_seconds: float
    internal_hosts: tuple[str, ...]


# Public functions

def load_mcp_settings(environ=None, env_file=ENV_FILE):
    """Build McpToolSettings from .env, or return None when the Application Agent is off.

    When environ is given (as in tests), only that mapping is used and no file is read.
    """

    # Read the .env file; real environment variables take priority over it
    if environ is None:
        environ = {**dotenv_values(env_file), **os.environ}

    # The agent is off unless it is switched on explicitly
    enabled = read_flag(read(environ, "APPLICATION_AGENT_ENABLED"))
    if not enabled:
        return None

    # Check every value without ever putting the URL or token in an error
    internal_hosts = read_hosts(read(environ, "MCP_TOOL_INTERNAL_HOSTS"))
    url, token = read(environ, "MCP_TOOL_URL"), read(environ, "MCP_TOOL_TOKEN")
    check_url(url, internal_hosts)
    check_token(token)
    timeout = read_timeout(read(environ, "MCP_TOOL_TIMEOUT_SECONDS"))

    settings = McpToolSettings(url=url, token=token, timeout_seconds=timeout, internal_hosts=internal_hosts)

    return settings


# Helper functions

def read(environ, name):

    value = (environ.get(name) or "").strip()

    return value


def read_flag(value):

    # Only true or false, in any case; blank means false
    text = value.lower()
    if text not in ("", "true", "false"):
        raise McpToolConfigError("APPLICATION_AGENT_ENABLED must be true or false")

    return text == "true"


def read_hosts(value):

    # A comma list of lowercase host names; blank entries are ignored
    hosts = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        if re.fullmatch(HOST_PATTERN, item) is None:
            raise McpToolConfigError("MCP_TOOL_INTERNAL_HOSTS must be lowercase host names")
        hosts.append(item)

    return tuple(hosts)


def check_url(value, internal_hosts):

    # urlsplit may raise for a bad port; its message may hold the URL, so it is replaced
    message = "MCP_TOOL_URL must be an https URL, or an http URL for a loopback or internal host"
    try:
        url = urlsplit(value)
        _ = url.port
    except ValueError:
        raise McpToolConfigError(message) from None

    # No credentials, query or fragment; a path such as /mcp is allowed
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise McpToolConfigError(message)

    # Plain HTTP only for loopback and the listed internal hosts
    if url.scheme == "https":
        return
    if url.scheme != "http" or (url.hostname not in LOOPBACK_HOSTS and url.hostname not in internal_hosts):
        raise McpToolConfigError(message)


def check_token(value):

    # 32-8192 printable ASCII characters
    message = "MCP_TOOL_TOKEN must be 32-8192 printable ASCII characters"
    if not MIN_TOKEN_LENGTH <= len(value) <= MAX_TOKEN_LENGTH:
        raise McpToolConfigError(message)

    for character in value:
        if not 33 <= ord(character) <= 126:
            raise McpToolConfigError(message)


def read_timeout(value):

    # Blank means the default; the message holds the name only
    message = f"MCP_TOOL_TIMEOUT_SECONDS must be above 0 and at most {MAX_TIMEOUT_SECONDS}"
    if not value:
        return DEFAULT_TIMEOUT_SECONDS

    try:
        seconds = float(value)
    except ValueError:
        raise McpToolConfigError(message) from None

    if not math.isfinite(seconds) or not 0 < seconds <= MAX_TIMEOUT_SECONDS:
        raise McpToolConfigError(message)

    return seconds
