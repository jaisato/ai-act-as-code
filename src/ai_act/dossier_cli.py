"""Offline dossier and evidence tooling."""

import argparse
from pathlib import Path
from typing import Any

from ai_act.contracts import ReleaseManifest
from ai_act.dataset import canonical, digest
from ai_act.evidence import EvidenceSeal, ReleaseEvidence, seal, verify_evidence
from ai_act.signatures import TrustStore, load_private


def register_commands(sub: Any) -> None:
    sign = sub.add_parser(
        "evidence-seal", help="Sign release evidence with the configured authority"
    )
    sign.add_argument("--input", type=Path, required=True)
    sign.add_argument("--private-file", type=Path, required=True)
    sign.add_argument("--output", type=Path, required=True)
    build = sub.add_parser(
        "dossier-build", help="Verify citations, render a dossier and sign its PDF"
    )
    build.add_argument("--seal", type=Path, required=True)
    build.add_argument("--subject", type=Path, required=True)
    build.add_argument("--artifact-dir", type=Path, required=True)
    build.add_argument("--trust-file", type=Path, required=True)
    build.add_argument("--c2pa-chain", type=Path, required=True)
    build.add_argument("--c2pa-key", type=Path, required=True)
    build.add_argument("--c2pa-anchors", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser(
        "dossier-verify", help="Verify an embedded PDF claim and companion bytes"
    )
    verify.add_argument("--input", type=Path, required=True)
    verify.add_argument("--subject", type=Path, required=True)
    verify.add_argument("--c2pa-anchors", type=Path, required=True)


COMMANDS = {"evidence-seal", "dossier-build", "dossier-verify"}


def run(args: argparse.Namespace) -> None:
    if args.command == "evidence-seal":
        sealed = seal(
            ReleaseEvidence.model_validate_json(args.input.read_bytes()),
            load_private(args.private_file),
        )
        with args.output.open("xb") as stream:
            stream.write(canonical(sealed.model_dump(mode="json")))
        return

    from ai_act.dossier import build_dossier, inspect_dossier, structured_metrics

    subject = ReleaseManifest.model_validate_json(args.subject.read_bytes())
    anchors = args.c2pa_anchors.read_text()
    if args.command == "dossier-verify":
        result = inspect_dossier(args.input, subject.model_dump(mode="json"), anchors)
    else:
        signed = EvidenceSeal.model_validate_json(args.seal.read_bytes())
        trust = TrustStore.model_validate_json(args.trust_file.read_bytes())
        body = verify_evidence(signed, subject, trust, args.artifact_dir)
        result = build_dossier(
            body,
            digest(signed.model_dump(mode="json")),
            args.output,
            args.c2pa_chain.read_bytes(),
            args.c2pa_key.read_bytes(),
            anchors,
            structured_metrics(body, args.artifact_dir),
        )
    print(canonical(result).decode(), end="")
