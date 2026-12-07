"""Run GA-219 synthetic acceptance in a disposable, private Docker network."""

import argparse
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Only the two documented, locally built test images may run in this workflow.
# An image argument cannot supply Docker options, a registry URL or an arbitrary tag.

TEST_IMAGES = ("govai-agent-privacy-check:ci", "govai-ci-agent-check:local")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image", required=True, choices=TEST_IMAGES, help="Locally built test image"
    )
    args = parser.parse_args()
    test_image = TEST_IMAGES[0] if args.image == TEST_IMAGES[0] else TEST_IMAGES[1]
    source = Path(__file__).resolve().parents[3]
    suffix = uuid.uuid4().hex[:12]
    network = "govai-privacy-check-" + suffix
    postgres = network + "-postgres"
    runner = network + "-runner"
    created = False
    exit_code = 1
    try:
        command("network", "create", "--internal", network)
        created = True
        command(
            "run",
            "--detach",
            "--name",
            postgres,
            "--network",
            network,
            "--network-alias",
            "privacy-postgres",
            "--env",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            "--tmpfs",
            "/var/lib/postgresql/data:rw,noexec,nosuid,size=256m",
            "postgres:16",
            "-c",
            "cluster_name=govai-privacy-disposable",
        )
        for _ in range(30):
            ready = subprocess.run(
                ["docker", "exec", postgres, "pg_isready", "-U", "postgres"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Disposable PostgreSQL did not become ready")
        result = subprocess.run(
            [
                "docker",
                "run",
                "--pull=never",
                "--rm",
                "--name",
                runner,
                "--network",
                network,
                "--mount",
                f"type=bind,source={source},target=/checks,readonly",
                "--workdir",
                "/checks/services/agent-service",
                "--env",
                "GOVAI_PRIVACY_POSTGRES_TEST=1",
                "--env",
                "LANGSMITH_TRACING=false",
                "--env",
                "LANGCHAIN_TRACING_V2=false",
                "--env",
                "OTEL_SDK_DISABLED=true",
                test_image,
                "python",
                "-m",
                "pytest",
                "tests/test_data_privacy_postgres.py",
                "-q",
                "-p",
                "no:cacheprovider",
                "--tb=short",
            ],
            check=False,
            timeout=180,
        )
        exit_code = result.returncode
    except (subprocess.SubprocessError, OSError, RuntimeError):
        print(
            "Local privacy database check could not complete; no shared server was used."
        )
        exit_code = 1
    finally:
        if created:
            # Only these generated names are removed. There are no published ports,
            # named volumes, shared networks, existing containers or real records.
            try:
                subprocess.run(
                    ["docker", "rm", "--force", runner, postgres],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
                cleanup = subprocess.run(
                    ["docker", "network", "rm", network],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
                if cleanup.returncode != 0:
                    raise RuntimeError("Test network was not removed")
            except (subprocess.SubprocessError, OSError, RuntimeError):
                print(f"Test cleanup incomplete; check only resources named {network}.")
                exit_code = 1
    return exit_code


def command(*arguments):
    subprocess.run(["docker", *arguments], check=True, timeout=180)


if __name__ == "__main__":
    sys.exit(main())
