"""Offline contracts, numeric replay and explicit model evaluation commands."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from ai_act.assessment import AssessmentRequest, replay_assessment
from ai_act.audit import AuditBody, AuditEvent
from ai_act.contracts import (
    ControlDefinition,
    ControlResult,
    EvidenceEnvelope,
    ReleaseManifest,
    SystemDescriptor,
)
from ai_act.dataset import canonical, manifest
from ai_act.extraction import CVExtraction
from ai_act.signatures import AuditBundle, Checkpoint, SignedCheckpoint, TrustStore


def export_contracts(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for contract in (
        SystemDescriptor,
        ReleaseManifest,
        EvidenceEnvelope,
        ControlDefinition,
        ControlResult,
        AssessmentRequest,
        CVExtraction,
        AuditBody,
        AuditEvent,
        Checkpoint,
        SignedCheckpoint,
        AuditBundle,
        TrustStore,
    ):
        (directory / f"{contract.__name__}.v1.schema.json").write_text(
            json.dumps(contract.model_json_schema(), indent=2, sort_keys=True) + "\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="aac")
    sub = parser.add_subparsers(dest="command", required=True)
    contracts = sub.add_parser("contracts", help="Export versioned JSON Schemas")
    contracts.add_argument("--output", type=Path, default=Path("contracts"))
    sub.add_parser("dataset-manifest", help="Describe the frozen synthetic dataset")
    sub.add_parser("train", help="Train on train/validation only; emit numeric model JSON")
    sub.add_parser("eval", help="Evaluate classifier on reserved synthetic reference inputs")
    live = sub.add_parser("eval-live", help="Explicit bounded real InferaGate pilot")
    live.add_argument("--split", choices=["validation", "test"], default="validation")
    live.add_argument("--limit", type=int, default=6)
    replay = sub.add_parser("replay", help="Recompute a retained assessment without LLM calls")
    replay.add_argument("--input", type=Path, required=True)
    keygen = sub.add_parser("audit-keygen", help="Create a new separated audit signing key")
    keygen.add_argument("--private-file", type=Path, required=True)
    keygen.add_argument("--trust-file", type=Path, required=True)
    snapshot = sub.add_parser("audit-snapshot", help="Sign a bounded consistent database range")
    snapshot.add_argument("--system-id", type=UUID, required=True)
    snapshot.add_argument("--after", type=int, default=0)
    snapshot.add_argument("--private-file", type=Path, required=True)
    snapshot.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("audit-verify", help="Verify using external trust and an anchor")
    verify.add_argument("--input", type=Path, required=True)
    verify.add_argument("--trust-file", type=Path, required=True)
    verify.add_argument("--anchor", type=Path, required=True)
    verify.add_argument("--system-id", type=UUID, required=True)
    args = parser.parse_args()
    if args.command == "contracts":
        export_contracts(args.output)
    elif args.command == "dataset-manifest":
        print(canonical(manifest()).decode(), end="")
    elif args.command == "replay":
        print(canonical(replay_assessment(json.loads(args.input.read_text()))).decode(), end="")
    elif args.command == "audit-keygen":
        from ai_act.signatures import generate_key

        generate_key(args.private_file, args.trust_file)
        print("New audit key and public trust written; private material not displayed.")
    elif args.command == "audit-snapshot":
        from sqlalchemy.orm import Session

        from ai_act.audit import lock_system, read_events
        from ai_act.db import engine_for
        from ai_act.settings import Settings
        from ai_act.signatures import load_private, sign_bundle

        if args.after < 0:
            parser.error("after must be nonnegative")
        engine = engine_for(Settings())
        with Session(engine) as session, session.begin():
            lock_system(session, args.system_id)
            events = read_events(session, args.system_id, args.after)
            bundle = sign_bundle(events, load_private(args.private_file))
        args.output.write_bytes(canonical(bundle.model_dump(mode="json")))
        print("Signed bounded audit batch; copy its checkpoint to independent custody.")
    elif args.command == "audit-verify":
        from ai_act.signatures import verify_bundle

        bundle = AuditBundle.model_validate_json(args.input.read_bytes())
        trust = TrustStore.model_validate_json(args.trust_file.read_bytes())
        anchor = SignedCheckpoint.model_validate_json(args.anchor.read_bytes())
        verified = verify_bundle(bundle, trust, anchor, args.system_id)
        print(
            canonical({"verified": True, "checkpoint": verified.model_dump(mode="json")}).decode(),
            end="",
        )
    elif args.command == "train":
        from ai_act.training import train

        print(canonical(train()).decode(), end="")
    elif args.command == "eval":
        from ai_act.training import evaluate

        report = evaluate()
        print(canonical(report).decode(), end="")
        if not report["passed"]:
            raise SystemExit(1)
    elif args.command == "eval-live":
        from ai_act.live_evaluation import evaluate_live
        from ai_act.settings import Settings

        report = evaluate_live(Settings(), args.split, args.limit)
        print(canonical(report).decode(), end="")
        if not report["passed"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
