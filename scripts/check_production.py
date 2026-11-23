"""Check the rendered native Linux deployment before starting any services."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ("api", "worker", "archiver", "bootstrap", "migrator")
DIGEST_IMAGE = re.compile(r"\S+@sha256:[a-f0-9]{64}")


def command(*argv: str) -> bytes:
    result = subprocess.run(  # noqa: S603 - explicit argv, no shell
        argv, cwd=ROOT, check=False, capture_output=True
    )
    if result.returncode:
        raise SystemExit(f"{' '.join(argv[:2])} failed; check Docker and the selected env file")
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument(
        "--host-tunnel", action="store_true", help="Include the loopback API origin"
    )
    parser.add_argument(
        "--config-only",
        action="store_true",
        help="Render without checking destination secret files",
    )
    args = parser.parse_args()

    compose = [
        "docker",
        "compose",
        "-p",
        "ai-act-as-code-prod",
        "--env-file",
        str(args.env_file.resolve(strict=True)),
        "-f",
        "compose.yaml",
        "-f",
        "compose.production.yaml",
        "--profile",
        "archive",
    ]
    if args.host_tunnel:
        compose += ["-f", "compose.production.tunnel.yaml"]
    config = json.loads(command(*compose, "config", "--format", "json"))
    services = config["services"]
    errors = []

    runtime_image = services["api"].get("image", "")
    for name in (*RUNTIME, "db"):
        service = services[name]
        image = service.get("image", "")
        if service.get("build") or not DIGEST_IMAGE.fullmatch(image):
            errors.append(f"{name}: requires a digest-pinned image")
        if name in RUNTIME and image != runtime_image:
            errors.append(f"{name}: runtime images must use the same digest")
        ports = service.get("ports", [])
        if name == "api" and args.host_tunnel:
            if (
                len(ports) != 1
                or ports[0].get("host_ip") != "127.0.0.1"
                or ports[0].get("target") != 8000
            ):
                errors.append("api: the tunnel origin must bind IPv4 loopback only")
        elif ports:
            errors.append(f"{name}: unexpected published port")

    archive = services["archiver"]["environment"]
    for name in ("AAC_ARCHIVE_ENDPOINT", "AAC_ARCHIVE_CHECKPOINT_ENDPOINT"):
        try:
            url = urlsplit(archive.get(name, ""))
        except ValueError:
            errors.append(f"{name}: invalid R2 endpoint")
            continue
        if (
            url.scheme != "https"
            or not (url.hostname or "").endswith(".r2.cloudflarestorage.com")
            or url.username
            or url.password
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            errors.append(f"{name}: requires an HTTPS R2 origin")
    buckets = [
        archive.get(name) for name in ("AAC_ARCHIVE_BUCKET", "AAC_ARCHIVE_CHECKPOINT_BUCKET")
    ]
    if not all(buckets) or buckets[0] == buckets[1]:
        errors.append("archiver: two distinct R2 bucket names are required")

    if not args.config_only:
        for name, secret in config["secrets"].items():
            filename = secret.get("file")
            path = Path(filename) if filename else None
            if path is None or not path.is_file() or not path.stat().st_size:
                errors.append(f"{name}: missing or empty destination file")

    engine = command("docker", "info", "--format", "{{.OSType}}/{{.Architecture}}").decode().strip()
    if not engine.startswith("linux/"):
        errors.append("Native Linux Docker Engine is required")
    print(
        json.dumps(
            {
                "passed": not errors,
                "scope": "compose_config_only" if args.config_only else "compose_and_local_files",
                "project": config["name"],
                "docker_engine": engine,
                "api_origin": "loopback" if args.host_tunnel else "docker_network",
                "errors": errors,
            },
            indent=2,
        )
    )
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
