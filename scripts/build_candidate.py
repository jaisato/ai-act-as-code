"""Build a source-bound candidate and evaluate it offline before recording its identity."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID

from promote_candidate import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
SANDBOX = [
    "docker",
    "run",
    "--rm",
    "--network",
    "none",
    "--read-only",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges:true",
]


def run(*command: str) -> bytes:
    return subprocess.check_output(command, cwd=ROOT)  # noqa: S603 - fixed argv, no shell


def evaluate(image: str, subject: dict[str, str], folder: Path) -> bytes:
    path = folder / "subject.json"
    path.write_text(json.dumps(subject, sort_keys=True) + "\n")
    return run(
        *SANDBOX,
        "--mount",
        f"type=bind,source={path},target=/subject.json,readonly",
        image,
        "aac",
        "candidate-eval",
        "--subject",
        "/subject.json",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system-id", type=UUID, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--publish", action="store_true", help="Publish a private candidate from GitHub Actions"
    )
    args = parser.parse_args()

    revision = run("git", "rev-parse", "HEAD").decode().strip()
    if args.publish and (
        os.environ.get("GITHUB_REPOSITORY") != "jaisato/ai-act-as-code"
        or os.environ.get("GITHUB_REF") != "refs/heads/main"
        or os.environ.get("GITHUB_SHA") != revision
    ):
        parser.error("Private candidate publishing requires the main workflow checkout")
    args.output.mkdir(parents=True, exist_ok=False)
    snapshot = run("git", "archive", "--format=tar", revision)
    source_digest = "sha256:" + hashlib.sha256(snapshot).hexdigest()
    image = "ai-act-as-code:candidate-" + revision
    tools = "ai-act-as-code:candidate-tools-" + revision
    for target, tag in (("runtime", image), ("release-tools", tools)):
        command = [
            "docker",
            "build",
            "--target",
            target,
            "--tag",
            tag,
            "--label",
            "org.opencontainers.image.source=https://github.com/jaisato/ai-act-as-code",
            "--label",
            f"org.opencontainers.image.revision={revision}",
            "--label",
            f"org.ai-act-as-code.source.digest={source_digest}",
            "-",
        ]
        subprocess.run(command, input=snapshot, cwd=ROOT, check=True)  # noqa: S603
    identity = run("docker", "image", "inspect", image, "--format", "{{.Id}}").decode().strip()
    runtime_fields = json.loads(
        run(
            *SANDBOX,
            image,
            "python",
            "-c",
            "import json; from ai_act.classifier import load_model; "
            "from ai_act.dataset import manifest; from ai_act.extraction import PROMPT_DIGEST; "
            "print(json.dumps(dict(model_digest=load_model()[1], "
            "dataset_digest=manifest()['dataset_digest'], prompt_digest=PROMPT_DIGEST)))",
        )
    )
    subject = {
        "schema_version": 1,
        "system_id": str(args.system_id),
        "git_commit": revision,
        "source_digest": source_digest,
        "image_digest": identity,
        "policy_digest": run(*SANDBOX, tools, "aac", "policy-digest").decode().strip(),
        **runtime_fields,
    }
    with tempfile.TemporaryDirectory(prefix="aac-candidate-") as directory:
        scratch = Path(directory)
        report = evaluate(image, subject, scratch)
        kind = "local_image_config_digest"
        reference = image
        if args.publish:
            run_id = os.environ["GITHUB_RUN_ID"]
            attempt = os.environ["GITHUB_RUN_ATTEMPT"]
            if not (run_id.isdecimal() and attempt.isdecimal()):
                raise SystemExit("invalid_workflow_run_identity")
            tag = f"{REGISTRY}:candidate-{revision}-{run_id}-{attempt}"
            run("docker", "tag", image, tag)
            run("docker", "push", tag)
            published = (
                run(
                    "docker",
                    "buildx",
                    "imagetools",
                    "inspect",
                    tag,
                    "--format",
                    "{{.Manifest.Digest}}",
                )
                .decode()
                .strip()
            )
            if not re.fullmatch(r"sha256:[a-f0-9]{64}", published):
                raise SystemExit("registry_did_not_return_an_immutable_manifest_digest")
            reference = f"{REGISTRY}@{published}"
            run("docker", "pull", reference)
            if (
                run("docker", "image", "inspect", reference, "--format", "{{.Id}}").decode().strip()
                != identity
            ):
                raise SystemExit("registry_image_differs_from_the_evaluated_local_image")
            subject["image_digest"] = published
            report = evaluate(reference, subject, scratch)
            kind = "private_registry_manifest_digest"
    metadata = {"scope": kind, "reference": reference, "image_config_digest": identity}
    (args.output / "subject.json").write_text(json.dumps(subject, sort_keys=True, indent=2) + "\n")
    (args.output / "candidate.json").write_bytes(report)
    (args.output / "build.json").write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n")
    print(json.dumps(metadata | {"git_commit": revision, "image_digest": subject["image_digest"]}))


if __name__ == "__main__":
    main()
