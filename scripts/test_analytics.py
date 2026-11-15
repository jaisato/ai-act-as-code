"""Run real PyIceberg/Arrow tests in native Docker with no network or credentials."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    docker = shutil.which("docker")
    if docker is None:
        raise SystemExit("Native Docker is required")
    image = "ai-act-as-code:analytics-test"
    for command in (
        [docker, "build", "--target", "analytics-test", "-t", image, "."],
        [
            docker,
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=256m",  # noqa: S108 - isolated native Docker tmpfs
            image,
        ],
    ):
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)  # noqa: S603 - fixed Docker argv
        if result.returncode:
            print(result.stdout)
            print(result.stderr)
            raise SystemExit(result.returncode)
        if "run" in command:
            print(result.stdout)
    print("Real Iceberg tests passed without network, credentials or original-store mounts.")


if __name__ == "__main__":
    main()
