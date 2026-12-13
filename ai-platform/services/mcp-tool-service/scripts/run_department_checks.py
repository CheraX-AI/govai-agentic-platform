"""Build/start Member 4's actual Go service, run checks, and stop only that process."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def run_checks(source: Path, pytest_args: list[str]) -> int:
    service = Path(__file__).resolve().parent.parent
    source = source.resolve()
    if not (source / "go.mod").is_file() or not (source / "cmd/api/main.go").is_file():
        raise ValueError("Expected Member 4's reviewed Go service source directory")
    go = shutil.which("go")
    if go is None:
        raise ValueError("Go 1.26 or newer is required to build the actual service")
    build_env = dict(os.environ)
    build_env.update({"GOTOOLCHAIN": "local", "GOPROXY": "off", "GOSUMDB": "off"})
    # This directory is created and owned by this runner. TemporaryDirectory only
    # cleans this explicit target; it never deletes source or an existing service.
    with tempfile.TemporaryDirectory(prefix="govai-department-checks-") as temporary:
        owned = Path(temporary).resolve()
        if owned.parent != Path(tempfile.gettempdir()).resolve():
            raise ValueError("Unexpected temporary build directory")
        executable = owned / ("department.exe" if os.name == "nt" else "department")
        print("Building Member 4's actual department service...", flush=True)
        subprocess.run(
            [go, "build", "-o", str(executable), "./cmd/api"],
            cwd=source,
            env=build_env,
            check=True,
        )
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env["DUMMY_DEPARTMENT_ADDR"] = f"127.0.0.1:{port}"
        env["GOVAI_DEPARTMENT_LIVE_URL"] = origin
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with (owned / "department.log").open("wb") as log:
            process = subprocess.Popen(
                [str(executable)],
                cwd=source,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
            try:
                end = time.monotonic() + 20
                while time.monotonic() < end:
                    if process.poll() is not None:
                        raise RuntimeError(
                            "The owned Go service exited before readiness"
                        )
                    try:
                        with urlopen(origin + "/services", timeout=1) as reply:
                            catalogue = json.load(reply)
                            if reply.status == 200 and catalogue.get("services"):
                                break
                    except (URLError, OSError, ValueError):
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Actual Go service did not become ready")
                print(
                    "PASS: actual Go service is ready; backend tests will not be skipped.",
                    flush=True,
                )
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "tests",
                        *pytest_args,
                        "--basetemp",
                        str(owned / "pytest"),
                    ],
                    cwd=service,
                    env=env,
                    check=False,
                )
                if result.returncode:
                    return result.returncode
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/check_live_department.py",
                        "--base-url",
                        origin,
                    ],
                    cwd=service,
                    env=env,
                    check=False,
                )
                return result.returncode
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                print(
                    "Stopped only the Go service process created by this runner.",
                    flush=True,
                )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    flags = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    try:
        return run_checks(args.source_dir, flags or ["-q"])
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print("FAIL: actual department test runner:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
