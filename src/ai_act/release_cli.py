"""CLI wiring for candidate checks and release evaluation."""

import argparse
import json
from pathlib import Path
from typing import Any

from ai_act.contracts import ReleaseManifest
from ai_act.dataset import canonical

COMMANDS = {"candidate-eval", "gate-release", "policy-digest"}


def register_commands(sub: Any) -> None:
    candidate = sub.add_parser("candidate-eval", help="Evaluate the packaged candidate model")
    candidate.add_argument("--subject", type=Path, required=True)
    gate = sub.add_parser("gate-release", help="Verify evidence and evaluate the release gate")
    for argument in (
        "subject",
        "seal",
        "trust-file",
        "artifact-dir",
        "dossier",
        "c2pa-anchors",
        "candidate-report",
    ):
        gate.add_argument("--" + argument, type=Path, required=True)
    sub.add_parser("policy-digest", help="Print the digest of the packaged policy and catalogue")


def run(args: argparse.Namespace) -> None:
    if args.command == "policy-digest":
        from ai_act.release_gate import POLICY_DIR, policy_digest

        print(
            policy_digest(
                (POLICY_DIR / "release.rego").read_bytes(),
                (POLICY_DIR / "controls.json").read_bytes(),
            )
        )
        return
    subject = ReleaseManifest.model_validate_json(args.subject.read_bytes())
    if args.command == "candidate-eval":
        from ai_act.candidate import evaluate_candidate

        result = evaluate_candidate(subject)
        passed = result["passed"]
    else:
        from ai_act.evidence import EvidenceSeal
        from ai_act.release_gate import evaluate_release
        from ai_act.signatures import TrustStore

        result = evaluate_release(
            EvidenceSeal.model_validate_json(args.seal.read_bytes()),
            subject,
            TrustStore.model_validate_json(args.trust_file.read_bytes()),
            args.artifact_dir,
            args.dossier,
            args.c2pa_anchors.read_text(),
            json.loads(args.candidate_report.read_bytes()),
        )
        passed = result["allow"]
    print(canonical(result).decode(), end="")
    if not passed:
        raise SystemExit(1)
