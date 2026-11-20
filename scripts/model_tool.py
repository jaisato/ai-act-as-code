"""Run ML tooling in native Docker; only explicit train replaces a source artifact."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["train", "eval", "eval-quality"])
    parser.add_argument("--verify-faulty-fixture", action="store_true")
    args = parser.parse_args()
    if args.verify_faulty_fixture and args.command != "eval-quality":
        parser.error("fixture verification requires eval-quality")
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
        ]
        + (["--fixture"] if args.verify_faulty_fixture else []),
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if result.returncode and not result.stdout.strip():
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
        if args.verify_faulty_fixture:
            if (
                result.returncode != 1
                or data["passed"] is not False
                or data["scope"] != "faulty_decisions_fixture"
                or {"macro_f1_below_minimum", "equalized_odds_gender"} - set(data["failures"])
            ):
                raise SystemExit("Evaluation failed to detect the expected faulty decisions")
        elif result.returncode:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
