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
from ai_act.dossier_cli import COMMANDS as DOSSIER_COMMANDS
from ai_act.dossier_cli import register_commands as register_dossier
from ai_act.dossier_cli import run as run_dossier
from ai_act.evidence import EvidenceSeal, ReleaseEvidence
from ai_act.extraction import CVExtraction
from ai_act.projection_contracts import ProjectionReport, RecoveredAudit
from ai_act.release_cli import COMMANDS as RELEASE_COMMANDS
from ai_act.release_cli import register_commands as register_release
from ai_act.release_cli import run as run_release
from ai_act.review import ReviewRequest, ReviewView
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
        RecoveredAudit,
        ProjectionReport,
        ReviewRequest,
        ReviewView,
        EvidenceSeal,
        ReleaseEvidence,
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
    live.add_argument("--fresh", action="store_true")
    live.add_argument("--layout", action="store_true")
    quality = sub.add_parser("eval-quality", help="Evaluate fixed synthetic holdout groups")
    quality.add_argument("--fixture", action="store_true")
    layout = sub.add_parser("eval-layout", help="Compare paired real-model evaluation artifacts")
    layout.add_argument("--original", type=Path, required=True)
    layout.add_argument("--perturbed", type=Path, required=True)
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
    archive = sub.add_parser("archive-once", help="Persist and deliver a signed archive batch")
    archive.add_argument("--system-id", type=UUID, required=True)
    recovery_parser = sub.add_parser(
        "archive-recover", help="Recover archived events against an external frontier"
    )
    recovery_parser.add_argument("--system-id", type=UUID, required=True)
    recovery_parser.add_argument("--frontier", type=Path, required=True)
    recovery_parser.add_argument("--output", type=Path, required=True)
    for command in ("r2-retention-inspect", "r2-retention-configure"):
        retention = sub.add_parser(
            command, help="Use separate Cloudflare configuration credentials"
        )
        retention.add_argument("--account-id", required=True)
        retention.add_argument("--bucket", required=True)
        retention.add_argument("--prefix", default="originals/")
        retention.add_argument("--days", type=int, default=365)
        retention.add_argument("--token-file", type=Path, required=True)
        retention.add_argument("--output", type=Path, required=True)
    projection = sub.add_parser("project-audit", help="Build/rebuild isolated Iceberg analytics")
    projection.add_argument("--input", type=Path, required=True)
    projection.add_argument("--frontier", type=Path, required=True)
    projection.add_argument("--trust-file", type=Path, required=True)
    projection.add_argument("--system-id", type=UUID, required=True)
    projection.add_argument("--warehouse", type=Path, required=True)
    projection.add_argument("--rebuild", action="store_true")
    projection.add_argument("--expire-before", help="ISO timestamp with timezone")
    projection.add_argument("--report", type=Path, required=True)
    projection.add_argument("--lineage", type=Path, required=True)
    reviews = sub.add_parser("eval-reviews", help="Compare paired audited human decisions")
    reviews.add_argument("--input", type=Path, required=True)
    reviews.add_argument("--anchor", type=Path, required=True)
    reviews.add_argument("--trust-file", type=Path, required=True)
    reviews.add_argument("--system-id", type=UUID, required=True)
    reviews.add_argument(
        "--source",
        choices=["synthetic_reference", "inferagate_live"],
        default="synthetic_reference",
    )
    register_dossier(sub)
    register_release(sub)
    args = parser.parse_args()
    if args.command == "contracts":
        export_contracts(args.output)
    elif args.command == "eval-reviews":
        from ai_act.review_evaluation import evaluate_reviews

        if args.input.stat().st_size > 70 * 1024 * 1024:
            raise SystemExit("recovery_input_too_large")
        review_report = evaluate_reviews(
            RecoveredAudit.model_validate_json(args.input.read_bytes()),
            TrustStore.model_validate_json(args.trust_file.read_bytes()),
            SignedCheckpoint.model_validate_json(args.anchor.read_bytes()),
            args.system_id,
            args.source,
        )
        print(canonical(review_report).decode(), end="")
        if not review_report["passed"]:
            raise SystemExit(1)
    elif args.command in RELEASE_COMMANDS:
        run_release(args)
    elif args.command in DOSSIER_COMMANDS:
        run_dossier(args)
    elif args.command == "project-audit":
        from datetime import datetime

        from ai_act.projection import project

        if args.input.stat().st_size > 70 * 1024 * 1024:
            raise SystemExit("recovery_input_too_large")
        recovery = RecoveredAudit.model_validate_json(args.input.read_bytes())
        frontier = SignedCheckpoint.model_validate_json(args.frontier.read_bytes())
        trust = TrustStore.model_validate_json(args.trust_file.read_bytes())
        projection_report, event = project(
            args.warehouse,
            recovery,
            trust,
            frontier,
            args.system_id,
            rebuild=args.rebuild,
            expire_before=datetime.fromisoformat(args.expire_before)
            if args.expire_before
            else None,
        )
        args.report.write_bytes(canonical(projection_report.model_dump(mode="json")))
        args.lineage.write_bytes(canonical(event))
        print(canonical(projection_report.model_dump(mode="json")).decode(), end="")
    elif args.command == "dataset-manifest":
        print(canonical(manifest()).decode(), end="")
    elif args.command == "replay":
        print(canonical(replay_assessment(json.loads(args.input.read_text()))).decode(), end="")
    elif args.command == "audit-keygen":
        from ai_act.signatures import generate_key

        generate_key(args.private_file, args.trust_file)
        print("New audit key and public trust written; private material not displayed.")
    elif args.command == "archive-once":
        from ai_act.archive_runtime import archive_single

        print(canonical(archive_single(args.system_id)).decode(), end="")
    elif args.command == "archive-recover":
        from ai_act.archival import recover_exports, save_recovery
        from ai_act.archive_runtime import RecoverySettings
        from ai_act.settings import Settings

        config = RecoverySettings()
        originals = config.reader(Settings().environment)
        trust = TrustStore.model_validate_json(config.trust_file.read_bytes())
        frontier = SignedCheckpoint.model_validate_json(args.frontier.read_bytes())
        events = recover_exports(originals, trust, frontier, args.system_id)
        save_recovery(args.output, events, frontier)
        print(
            canonical(
                {
                    "recovered_events": len(events),
                    "through_sequence": frontier.checkpoint.last_sequence,
                }
            ).decode(),
            end="",
        )
    elif args.command in {"r2-retention-inspect", "r2-retention-configure"}:
        from ai_act.retention import r2_retention

        report = r2_retention(
            args.account_id,
            args.bucket,
            args.prefix,
            args.days,
            args.token_file,
            configure=args.command == "r2-retention-configure",
        )
        args.output.write_bytes(canonical(report))
        print("R2 retention inspection recorded; administrator-removable, not strict WORM.")
        if not report["sufficient"]:
            raise SystemExit(1)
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
    elif args.command == "eval-layout":
        from ai_act.robustness import compare_layout

        layout_report = compare_layout(
            json.loads(args.original.read_bytes()), json.loads(args.perturbed.read_bytes())
        )
        print(canonical(layout_report).decode(), end="")
        if not layout_report["passed"]:
            raise SystemExit(1)
    elif args.command == "eval-quality":
        from ai_act.quality import evaluate_quality

        quality_report = evaluate_quality(args.fixture)
        print(canonical(quality_report).decode(), end="")
        if not quality_report["passed"]:
            raise SystemExit(1)
    elif args.command == "eval-live":
        from ai_act.live_evaluation import evaluate_live
        from ai_act.settings import Settings

        report = evaluate_live(
            Settings(), args.split, args.limit, fresh=args.fresh, layout=args.layout
        )
        print(canonical(report).decode(), end="")
        if not report["passed"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
