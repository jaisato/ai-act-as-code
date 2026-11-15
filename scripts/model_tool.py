"""Run ML tooling in native Docker; only explicit train replaces a source artifact."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["train", "eval"])
    args = parser.parse_args()
    docker = shutil.which("docker")
    if docker is None:
        raise SystemExit("Native Docker is required")
    result = subprocess.run(  # noqa: S603 - fixed native Docker tooling, no shell
        [
            docker,
            "compose",
            "--profile",
            "tools",
            "run",
            "--build",
            "--rm",
            "--no-deps",
            "trainer",
            "aac",
            args.command,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
    # BuildKit can put progress before the JSON; the CLI's final nonempty line is the artifact.
    data = json.loads(result.stdout.strip().splitlines()[-1])
    if args.command == "train":
        destination = ROOT / "src/ai_act/assets/model.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(
                data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
            )
            + "\n"
        )
        print("Frozen numeric model written to src/ai_act/assets/model.json")
    else:
        print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
