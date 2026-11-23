"""Disposable native Docker stack. Never uses the user's local database volume."""

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from smoke import exercise

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    docker = shutil.which("docker")
    if docker is None:
        raise SystemExit("Native Docker Engine and Compose are required")
    suffix = uuid4().hex[:12]
    project = "aac-test-" + suffix
    env = os.environ | {
        "AAC_HTTP_PORT": "0",
        "AAC_DB_NAME": "aac_test_" + suffix,
        "AAC_IMAGE": "ai-act-as-code:test-" + suffix,
        "AAC_SECRETS_DIR": str(ROOT / ".local/secrets"),
        "AAC_ENVIRONMENT": "test",
        "COMPOSE_PROFILES": "",
    }
    command = [
        docker,
        "compose",
        "-p",
        project,
        "-f",
        "compose.yaml",
        "-f",
        "compose.override.yaml",
        "-f",
        "compose.archive.local.yaml",
        "-f",
        "compose.archive.test.yaml",
        "--profile",
        "archive",
    ]

    telemetry = os.environ.get("AAC_TEST_OTEL") == "1"
    if telemetry:
        command.extend(["-f", "compose.telemetry.local.yaml"])

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - fixed Docker argv, no shell
            command + list(args), cwd=ROOT, env=env, check=True, text=True, capture_output=True
        )  # noqa: S603 - fixed argv, no shell

    try:
        production_env = env | {
            "AAC_REGISTRY_IMAGE": "ghcr.io/jaisato/ai-act-as-code",
            "AAC_IMAGE_DIGEST": "sha256:" + "a" * 64,
            "AAC_ANALYTICS_REGISTRY_IMAGE": "ghcr.io/jaisato/ai-act-as-code-analytics",
            "AAC_ANALYTICS_IMAGE_DIGEST": "sha256:" + "b" * 64,
        }
        rendered = subprocess.run(  # noqa: S603 - fixed configuration validation
            [
                docker,
                "compose",
                "-f",
                "compose.yaml",
                "-f",
                "compose.production.yaml",
                "-f",
                "compose.production.analytics.yaml",
                "--profile",
                "archive",
                "--profile",
                "analytics",
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
            env=production_env,
            check=True,
            text=True,
            capture_output=True,
        )
        production = json.loads(rendered.stdout)["services"]
        for name in ("api", "worker", "migrator", "bootstrap", "archiver", "analytics"):
            if (
                production[name].get("ports")
                or production[name].get("build")
                or "@sha256:" not in production[name]["image"]
            ):
                raise RuntimeError(
                    "production overlay must use immutable images without public ports"
                )
        if production["db"].get("ports"):
            raise RuntimeError("production database must remain private")
        analytics = production["analytics"]
        if analytics.get("network_mode") != "none" or analytics.get("secrets"):
            raise RuntimeError("analytics must have no network or secrets")
        if int(analytics.get("mem_limit", 0)) != 1024**3 or float(analytics.get("cpus", 0)) != 1:
            raise RuntimeError("analytics must remain limited to 1 GiB and one CPU")
        forbidden = {
            "audit_signing_key",
            "archive_credentials",
            "checkpoint_credentials",
            "db_admin_password",
            "db_archiver_password",
        }
        for name in ("api", "worker"):
            if {item["source"] for item in production[name].get("secrets", [])} & forbidden:
                raise RuntimeError("domain writers must not receive archive/admin credentials")
        print(
            "Production overlay passed: digest deployment, no builds or published ports.",
            flush=True,
        )
        print(f"Starting isolated PostgreSQL/API/worker stack: {project}", flush=True)
        run("build", "api", "tester")
        subprocess.run(  # noqa: S603 - fixed local fixture script and explicit image
            [sys.executable, "scripts/init_archive_local.py", "--image", env["AAC_IMAGE"]],
            cwd=ROOT,
            check=True,
        )  # noqa: S603 - fixed native fixture preparation
        run("up", "--build", "--wait", "--wait-timeout", "180")
        port = run("port", "api", "8000").stdout.strip()
        exercise("http://" + port, ROOT / ".local/api-tokens.json")
        run("stop", "worker", "archiver")
        print("Running real PostgreSQL integration tests with worker stopped.", flush=True)
        result = run("--profile", "test", "run", "--build", "--rm", "tester")
        print(
            "\n".join(
                line
                for line in result.stdout.splitlines()
                if line.strip() and not line.startswith("#")
            ),
            flush=True,
        )
        exercise(
            "http://" + port,
            ROOT / ".local/api-tokens.json",
            before_wait=lambda: run("start", "worker", "archiver"),
        )
        print("A job queued while the worker was down completed after restart.", flush=True)
        if telemetry:
            expected = ("aac.http.duration", "aac.job.attempts", "aac.archive.batches")
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                logs = run("logs", "--tail", "1200", "otel-collector").stdout
                if all(metric in logs for metric in expected):
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Expected API, worker and archivist OTLP metrics not received")
            print("OTLP receiver observed API, job and archive metrics.", flush=True)

        print(json.dumps({"project": project, "postgres": "real", "result": "passed"}), flush=True)
    except subprocess.CalledProcessError as error:
        print(error.stdout)
        print(error.stderr)
        with suppress(subprocess.CalledProcessError):
            print(run("logs", "--tail", "40", "api", "worker", "migrator").stdout)
        raise SystemExit(1) from None
    finally:
        run("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
