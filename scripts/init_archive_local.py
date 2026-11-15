"""Prepare native local S3 fixture secrets and a separated development signing key."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path


def initialize(image: str) -> None:
    folder = Path(".local/archive").resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.stat().st_mode & 0o077:
        raise SystemExit("Archive secret directory must be private")
    for name in ("store-access-key", "store-secret-key"):
        path = folder / name
        if not path.exists():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
            with os.fdopen(descriptor, "w") as file:
                file.write(secrets.token_urlsafe(32))
    for name in ("archive-credentials.json", "checkpoint-credentials.json"):
        path = folder / name
        if not path.exists():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
            with os.fdopen(descriptor, "w") as file:
                json.dump(
                    {
                        "access_key_id": (folder / "store-access-key").read_text(),
                        "secret_access_key": (folder / "store-secret-key").read_text(),
                    },
                    file,
                )
    private, trust = folder / "signing-key", folder / "trust.json"
    if private.exists() != trust.exists():
        raise SystemExit("Incomplete signer material; inspect without replacing it")
    if not private.exists():
        docker = shutil.which("docker")
        if not docker:
            raise SystemExit("Native Docker is required")
        subprocess.run(  # noqa: S603 - explicit Docker argv; no shell or provider credentials
            [
                docker,
                "run",
                "--rm",
                "--network",
                "none",
                "--read-only",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--mount",
                f"type=bind,source={folder},target=/keys",
                image,
                "aac",
                "audit-keygen",
                "--private-file",
                "/keys/signing-key",
                "--trust-file",
                "/keys/trust.json",
            ],
            check=True,
        )  # noqa: S603
    print("Local archive fixture prepared; credentials preserved and not displayed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="ai-act-as-code:dev")
    initialize(parser.parse_args().image)
