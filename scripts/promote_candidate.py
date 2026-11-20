"""Verify a registry candidate and promote the exact manifest after OPA allows it."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "ghcr.io/jaisato/ai-act-as-code"
TOOLS = "ai-act-as-code:release-tools"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--digest", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--trust", type=Path, required=True)
    parser.add_argument("--promote", action="store_true")
    args = parser.parse_args()
    image_digest = args.digest
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_digest):
        parser.error("candidate must use an immutable digest")
    docker, git = shutil.which("docker"), shutil.which("git")
    if not docker or not git:
        raise SystemExit("Native Docker and git are required")

    def run(argv: list[str]) -> bytes:
        return subprocess.check_output(argv, cwd=ROOT)  # noqa: S603 - explicit argv, no shell

    candidate = REGISTRY + "@" + image_digest
    bundle = args.bundle.resolve(strict=True)
    trust = args.trust.resolve(strict=True)
    subject = json.loads((bundle / "subject.json").read_bytes())
    revision = subject["git_commit"]
    if subject["image_digest"] != image_digest or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise SystemExit("candidate_subject_mismatch")
    run([git, "merge-base", "--is-ancestor", revision, "HEAD"])
    snapshot = run([git, "archive", "--format=tar", revision])
    source_digest = "sha256:" + hashlib.sha256(snapshot).hexdigest()
    if subject["source_digest"] != source_digest:
        raise SystemExit("candidate_source_digest_mismatch")
    run([docker, "pull", candidate])
    image = json.loads(run([docker, "image", "inspect", candidate]))[0]
    labels = image["Config"].get("Labels") or {}
    if (
        candidate not in image["RepoDigests"]
        or labels.get("org.opencontainers.image.revision") != revision
        or labels.get("org.ai-act-as-code.source.digest") != source_digest
    ):
        raise SystemExit("candidate_image_identity_mismatch")
    sandbox = [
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
    ]
    report = run(
        sandbox
        + [
            "--mount",
            f"type=bind,source={bundle / 'subject.json'},target=/subject.json,readonly",
            candidate,
            "aac",
            "candidate-eval",
            "--subject",
            "/subject.json",
        ]
    )

    # Only the actual output from that container reaches the release gate.
    with tempfile.TemporaryDirectory(prefix="aac-candidate-") as temp:
        path = Path(temp) / "report.json"
        path.write_bytes(report)
        path.chmod(0o444)
        gate = run(
            sandbox
            + [
                "--mount",
                f"type=bind,source={bundle},target=/bundle,readonly",
                "--mount",
                (
                    f"type=bind,source={trust / 'evidence-trust.json'},"
                    "target=/trust/evidence-trust.json,readonly"
                ),
                "--mount",
                (
                    f"type=bind,source={trust / 'c2pa-anchors.pem'},"
                    "target=/trust/c2pa-anchors.pem,readonly"
                ),
                "--mount",
                f"type=bind,source={path},target=/candidate.json,readonly",
                TOOLS,
                "aac",
                "gate-release",
                "--subject",
                "/bundle/subject.json",
                "--seal",
                "/bundle/evidence.json",
                "--artifact-dir",
                "/bundle/artifacts",
                "--trust-file",
                "/trust/evidence-trust.json",
                "--dossier",
                "/bundle/dossier",
                "--c2pa-anchors",
                "/trust/c2pa-anchors.pem",
                "--candidate-report",
                "/candidate.json",
            ]
        )
    result = json.loads(gate)
    if result.get("allow") is not True or result.get("subject") != subject:
        raise SystemExit("release_gate_denied")
    if args.promote:
        tag = REGISTRY + ":approved-sha256-" + image_digest.removeprefix("sha256:")
        run(
            [
                docker,
                "buildx",
                "imagetools",
                "create",
                "--prefer-index=false",
                "--tag",
                tag,
                candidate,
            ]
        )
        observed = (
            run(
                [docker, "buildx", "imagetools", "inspect", tag, "--format", "{{.Manifest.Digest}}"]
            )
            .decode()
            .strip()
        )
        if observed != image_digest:
            raise SystemExit("registry_promoted_digest_mismatch")
        result["registry_tag"] = tag
    result["tested_image_digest"] = image_digest
    print(json.dumps(result, sort_keys=True))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a") as stream:
            stream.write("approved_digest=" + image_digest + "\n")


if __name__ == "__main__":
    main()
