"""Check settings parsing and the plain-HTTP host rule without any department."""

import pytest

from govai_mcp.adapters.department.http import validate_base_url
from govai_mcp.config import ConfigError, load_settings

TOKEN = "t" * 40


def base_env(**extra):
    env = {
        "GOVAI_MCP_MODE": "department-http",
        "GOVAI_DEPARTMENT_BASE_URL": "http://127.0.0.1:5004",
        "GOVAI_DEPARTMENT_PINS_FILE": "pins.json",
    }
    env.update(extra)
    return env


def http_env(**extra):
    env = base_env(GOVAI_MCP_TRANSPORT="http", MCP_TOOL_TOKEN=TOKEN)
    env.update(extra)
    return env


def test_defaults_for_stdio():
    settings = load_settings(base_env())
    assert settings.transport == "stdio"
    assert settings.department_timeout_seconds == 2
    assert settings.tool_timeout_seconds == 5
    assert settings.max_document_bytes == 65536
    assert settings.cache_seconds == 30
    assert settings.synthetic is True
    assert settings.internal_hosts == ()
    assert settings.http_port == 8040
    assert settings.tool_token is None


@pytest.mark.parametrize("mode", [None, "mock", "  "])
def test_mode_must_be_department_http(mode):
    env = base_env()
    if mode is None:
        env.pop("GOVAI_MCP_MODE")
    else:
        env["GOVAI_MCP_MODE"] = mode
    with pytest.raises(ConfigError) as caught:
        load_settings(env)
    assert str(caught.value) == (
        "set GOVAI_MCP_MODE=department-http; mock startup has been removed."
    )


@pytest.mark.parametrize(
    "missing", ["GOVAI_DEPARTMENT_BASE_URL", "GOVAI_DEPARTMENT_PINS_FILE"]
)
def test_url_and_pins_are_required(missing):
    env = base_env()
    env.pop(missing)
    with pytest.raises(ConfigError, match="HTTP mode requires"):
        load_settings(env)


def test_http_requires_a_valid_token():
    env = http_env()
    env.pop("MCP_TOOL_TOKEN")
    with pytest.raises(ConfigError, match="MCP_TOOL_TOKEN"):
        load_settings(env)
    short = http_env(MCP_TOOL_TOKEN="s" * 31)
    with pytest.raises(ConfigError, match="MCP_TOOL_TOKEN"):
        load_settings(short)


def test_http_with_a_valid_token_works():
    settings = load_settings(http_env())
    assert settings.transport == "http"
    assert settings.tool_token.get_secret_value() == TOKEN


@pytest.mark.parametrize(
    "name,value",
    [
        ("GOVAI_DEPARTMENT_TIMEOUT_SECONDS", "6"),
        ("GOVAI_DEPARTMENT_TIMEOUT_SECONDS", "0"),
        ("GOVAI_MCP_TOOL_TIMEOUT_SECONDS", "31"),
        ("GOVAI_DEPARTMENT_CACHE_SECONDS", "3601"),
        ("GOVAI_DEPARTMENT_MAX_DOCUMENT_BYTES", "1023"),
        ("GOVAI_DEPARTMENT_MAX_DOCUMENT_BYTES", "5242881"),
    ],
)
def test_out_of_range_numbers_fail(name, value):
    with pytest.raises(ConfigError) as caught:
        load_settings(base_env(**{name: value}))
    assert name in str(caught.value)


def test_non_numeric_value_names_the_variable_not_the_value():
    with pytest.raises(ConfigError) as caught:
        load_settings(base_env(GOVAI_DEPARTMENT_CACHE_SECONDS="abc-secret"))
    assert "GOVAI_DEPARTMENT_CACHE_SECONDS" in str(caught.value)
    assert "abc-secret" not in str(caught.value)


def test_synthetic_flag_accepts_only_true_or_false():
    assert (
        load_settings(base_env(GOVAI_DEPARTMENT_SYNTHETIC="FALSE")).synthetic is False
    )
    with pytest.raises(ConfigError):
        load_settings(base_env(GOVAI_DEPARTMENT_SYNTHETIC="maybe"))


def test_internal_hosts_are_parsed_and_checked():
    settings = load_settings(
        base_env(GOVAI_DEPARTMENT_INTERNAL_HOSTS="dept-one, dept.govai.svc ,,")
    )
    assert settings.internal_hosts == ("dept-one", "dept.govai.svc")
    with pytest.raises(ConfigError):
        load_settings(base_env(GOVAI_DEPARTMENT_INTERNAL_HOSTS="Bad_Host"))


def test_non_loopback_bind_needs_allowed_hosts():
    with pytest.raises(ConfigError, match="GOVAI_MCP_ALLOWED_HOSTS"):
        load_settings(http_env(GOVAI_MCP_HTTP_HOST="0.0.0.0"))
    settings = load_settings(
        http_env(GOVAI_MCP_HTTP_HOST="0.0.0.0", GOVAI_MCP_ALLOWED_HOSTS="mcp:*")
    )
    assert settings.allowed_hosts == ("mcp:*",)


@pytest.mark.parametrize("entry", ["no-port", "UPPER:8040", "bad host:80", "host:port"])
def test_malformed_allowed_hosts_entry_fails(entry):
    with pytest.raises(ConfigError, match="GOVAI_MCP_ALLOWED_HOSTS must be"):
        load_settings(http_env(GOVAI_MCP_ALLOWED_HOSTS=entry))


def test_internal_host_allows_plain_http():
    url = "http://dummy-department-service"
    assert validate_base_url(url, ("dummy-department-service",)) == url + "/"


def test_internal_host_without_allowlist_is_rejected():
    with pytest.raises(ValueError):
        validate_base_url("http://dummy-department-service")


def test_blank_core_url_leaves_the_core_settings_off():
    settings = load_settings(base_env())
    assert settings.core_base_url is None
    assert settings.core_token is None
    assert settings.core_ca_file is None


def test_core_url_needs_the_core_token():
    with pytest.raises(ConfigError) as caught:
        load_settings(base_env(GOVAI_CORE_BASE_URL="https://core.example.test:5002"))
    assert "MCP_CORE_TOKEN" in str(caught.value)


def test_valid_core_settings_are_read():
    settings = load_settings(
        base_env(
            GOVAI_CORE_BASE_URL="https://core.example.test:5002",
            MCP_CORE_TOKEN=TOKEN,
            GOVAI_CORE_CA_FILE="ca.pem",
            GOVAI_CORE_TIMEOUT_SECONDS="4",
        )
    )
    assert settings.core_base_url == "https://core.example.test:5002"
    assert settings.core_token.get_secret_value() == TOKEN
    assert settings.core_timeout_seconds == 4
    assert str(settings.core_ca_file) == "ca.pem"


def test_core_timeout_above_five_is_refused():
    with pytest.raises(ConfigError):
        load_settings(
            base_env(
                GOVAI_CORE_BASE_URL="https://core.example.test:5002",
                MCP_CORE_TOKEN=TOKEN,
                GOVAI_CORE_TIMEOUT_SECONDS="6",
            )
        )
