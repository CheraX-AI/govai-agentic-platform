"""Verify installed package startup through its actual stdio entry point."""

import os
import subprocess
import sys
from pathlib import Path

import govai_mcp


def child_environment():
    env = dict(os.environ)
    # Forward the package location actually imported here so the subprocess
    # exercises the same source checkout or installed wheel as this test.
    parent = str(Path(govai_mcp.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = parent + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return env


def test_removed_mock_startup_is_rejected_from_another_directory(tmp_path):
    env = child_environment()
    env["GOVAI_MCP_MODE"] = "mock"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "govai_mcp"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert "mock startup has been removed" in result.stderr


def test_packaged_entrypoint_requires_explicit_http_mode(tmp_path):
    env = child_environment()
    env.pop("GOVAI_MCP_MODE", None)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "govai_mcp"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert "set GOVAI_MCP_MODE=department-http" in result.stderr


def test_http_startup_requires_url_and_pins_not_a_fixture_fallback(tmp_path):
    env = child_environment()
    env["GOVAI_MCP_MODE"] = "department-http"
    env.pop("GOVAI_DEPARTMENT_BASE_URL", None)
    env.pop("GOVAI_DEPARTMENT_PINS_FILE", None)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "govai_mcp"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert "HTTP mode requires" in result.stderr
