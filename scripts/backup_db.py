"""Export a PostgreSQL snapshot into an authenticated encrypted file."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import BinaryIO

ROOT = Path(__file__).resolve().parents[1]
CRYPTO_IMAGE = "ai-act-as-code:backup-tool"


def crypto_command(docker: str, key: Path, mode: str) -> list[str]:
    if key.is_symlink() or not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Use a regular 32-byte key file restricted to its owner")
    return [
        docker,
        "run",
        "--rm",
        "-i",
        "--read-only",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--security-opt",
        "no-new-privileges:true",
        "--mount",
        f"type=bind,source={key.absolute()},target=/key,readonly",
        CRYPTO_IMAGE,
        "python",
        "-m",
        "ai_act.backup_stream",
        mode,
        "--key-file",
        "/key",
    ]


def ciphertext(compose: list[str], docker: str, key: Path, out: BinaryIO) -> None:
    cmd = crypto_command(docker, key, "encrypt")
    with subprocess.Popen(  # noqa: S603 - explicit PostgreSQL and Docker argv
        compose
        + ["exec", "-T", "db", "sh", "-c", 'exec pg_dump -U postgres -Fc --dbname="$POSTGRES_DB"'],
        cwd=ROOT,
        stdout=subprocess.PIPE,
    ) as source:
        try:
            result = subprocess.run(cmd, stdin=source.stdout, stdout=out, check=False)  # noqa: S603
        finally:
            if source.stdout:
                source.stdout.close()
        if source.wait() or result.returncode:
            raise SystemExit("Backup failed; encrypted snapshot was discarded")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("Native Docker is required")
    with tempfile.NamedTemporaryFile(dir=args.output.parent, prefix=".aac-backup-") as temporary:
        ciphertext([docker, "compose"], docker, args.key, temporary)
        temporary.flush()
        os.fsync(temporary.fileno())
        os.link(temporary.name, args.output)
    print("Authenticated encrypted backup written.")


if __name__ == "__main__":
    main()
