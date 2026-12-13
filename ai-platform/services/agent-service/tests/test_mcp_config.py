"""Tests for app/tools/mcp_config.py: Application Agent settings, and errors that never show secrets."""

import pytest

from app.tools.mcp_config import McpToolConfigError, load_mcp_settings

TOKEN = "t" * 40
URL = "https://mcp.example.test/mcp"


def env(**overrides):

    # A complete set of values with the agent on, some replaced
    values = {"APPLICATION_AGENT_ENABLED": "true", "MCP_TOOL_URL": URL, "MCP_TOOL_TOKEN": TOKEN}
    values.update(overrides)

    return values


def load_fails(**overrides):

    # The error a bad set of values raises
    with pytest.raises(McpToolConfigError) as caught:
        load_mcp_settings(environ=env(**overrides))

    return str(caught.value)


# Switch

def test_unset_or_disabled_agent_returns_none():

    assert load_mcp_settings(environ={}) is None
    assert load_mcp_settings(environ=env(APPLICATION_AGENT_ENABLED="false")) is None


def test_switch_must_be_true_or_false():

    assert "APPLICATION_AGENT_ENABLED" in load_fails(APPLICATION_AGENT_ENABLED="maybe")


def test_switch_is_case_insensitive():

    assert load_mcp_settings(environ=env(APPLICATION_AGENT_ENABLED="TRUE")) is not None


# Required values

def test_enabled_without_url_or_token_fails():

    assert "MCP_TOOL_URL" in load_fails(MCP_TOOL_URL="")
    assert "MCP_TOOL_TOKEN" in load_fails(MCP_TOOL_TOKEN="")


def test_https_url_works_with_the_defaults():

    settings = load_mcp_settings(environ=env())

    assert settings.url == URL
    assert settings.token.get_secret_value() == TOKEN
    assert settings.timeout_seconds == 10
    assert settings.internal_hosts == ()


def test_plain_http_loopback_works():

    assert load_mcp_settings(environ=env(MCP_TOOL_URL="http://127.0.0.1:8040/mcp")) is not None


def test_plain_http_internal_host_needs_the_allowlist():

    url = "http://mcp-tool-service:8040/mcp"

    load_fails(MCP_TOOL_URL=url)
    settings = load_mcp_settings(environ=env(MCP_TOOL_URL=url, MCP_TOOL_INTERNAL_HOSTS="mcp-tool-service"))

    assert settings.internal_hosts == ("mcp-tool-service",)


@pytest.mark.parametrize("url", ["https://user:pw@mcp.example.test/mcp", "https://mcp.example.test/mcp?x=1", "https://mcp.example.test/mcp#f"])
def test_url_with_credentials_query_or_fragment_fails(url):

    load_fails(MCP_TOOL_URL=url)


def test_bad_internal_host_name_fails():

    assert "MCP_TOOL_INTERNAL_HOSTS" in load_fails(MCP_TOOL_INTERNAL_HOSTS="Bad_Host")


def test_short_token_fails():

    load_fails(MCP_TOOL_TOKEN="s" * 31)


@pytest.mark.parametrize("timeout", ["0", "31", "nan", "abc"])
def test_timeout_out_of_range_fails(timeout):

    assert "MCP_TOOL_TIMEOUT_SECONDS" in load_fails(MCP_TOOL_TIMEOUT_SECONDS=timeout)


# Secrets

def test_errors_never_hold_the_token_or_the_url():

    bad_url = "http://secret-host.example.test/mcp"
    messages = [
        load_fails(MCP_TOOL_URL=bad_url),
        load_fails(MCP_TOOL_TOKEN="short-secret-token"),
        load_fails(MCP_TOOL_TIMEOUT_SECONDS="99-secret"),
    ]

    for message in messages:
        assert TOKEN not in message
        assert "secret-host" not in message
        assert "short-secret-token" not in message
        assert "99-secret" not in message
