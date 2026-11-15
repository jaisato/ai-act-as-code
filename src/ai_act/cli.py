"""Offline contracts, numeric replay and explicit model evaluation commands."""

import argparse
import json
from pathlib import Path

from ai_act.assessment import AssessmentRequest, replay_assessment
from ai_act.contracts import (
    ControlDefinition,
    ControlResult,
    EvidenceEnvelope,
    ReleaseManifest,
    SystemDescriptor,
)
from ai_act.dataset import canonical, manifest
from ai_act.extraction import CVExtraction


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
    args = parser.parse_args()
    if args.command == "contracts":
        export_contracts(args.output)
    elif args.command == "dataset-manifest":
        print(canonical(manifest()).decode(), end="")
    elif args.command == "replay":
        print(canonical(replay_assessment(json.loads(args.input.read_text()))).decode(), end="")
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
