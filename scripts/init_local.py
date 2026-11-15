"""Generate a coherent ignored credential bundle without displaying secrets."""

import argparse
import hashlib
import json
import os
import secrets
import tempfile
from pathlib import Path


def initialize(directory: Path) -> None:
    expected = [
        "db_admin_password",
        "db_migrator_password",
        "db_runtime_password",
        "principals.json",
    ]
    if directory.exists():
        if (
            all((directory / "secrets" / name).is_file() for name in expected)
            and (directory / "api-tokens.json").is_file()
        ):
            path = directory / "secrets/db_archiver_password"
            if not path.exists():
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
                with os.fdopen(descriptor, "w") as file:
                    file.write(secrets.token_urlsafe(32) + "\n")
            print(f"Existing credentials preserved in {directory}")
            return
        raise SystemExit(
            "Incomplete credential directory; inspect it before continuing. No overwrite."
        )
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".aac-bootstrap-", dir=directory.parent) as temporary:
        root = Path(temporary) / "bundle"
        root.mkdir(mode=0o700)
        (root / "secrets").mkdir(mode=0o700)
        for name in expected[:3]:
            path = root / "secrets" / name
            path.write_text(secrets.token_urlsafe(32) + "\n")
            # Parent is private. Readable inside non-root Docker secret bind mounts.
            path.chmod(0o444)
        path = root / "secrets/db_archiver_password"
        path.write_text(secrets.token_urlsafe(32) + "\n")
        path.chmod(0o444)
        tokens = {role: secrets.token_urlsafe(32) for role in ("operator", "reviewer", "auditor")}
        principals = {
            "schema_version": 1,
            "principals": [
                {
                    "subject": f"local-{role}",
                    "roles": [role],
                    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                }
                for role, token in tokens.items()
            ],
        }
        (root / "secrets" / "principals.json").write_text(json.dumps(principals, indent=2) + "\n")
        (root / "secrets" / "principals.json").chmod(0o444)
        (root / "api-tokens.json").write_text(json.dumps(tokens, indent=2) + "\n")
        (root / "api-tokens.json").chmod(0o600)
        os.rename(root, directory)
    print(f"Credentials created in {directory}; tokens are in its private api-tokens.json file.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=Path(".local"))
    initialize(parser.parse_args().directory)
