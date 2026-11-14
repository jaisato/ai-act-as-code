"""Offline contract tooling; runtime commands are added in phase 1."""

import argparse
import json
from pathlib import Path

from ai_act.contracts import (
    ControlDefinition,
    ControlResult,
    EvidenceEnvelope,
    ReleaseManifest,
    SystemDescriptor,
)


def export_contracts(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for contract in (
        SystemDescriptor,
        ReleaseManifest,
        EvidenceEnvelope,
        ControlDefinition,
        ControlResult,
    ):
        (directory / f"{contract.__name__}.v1.schema.json").write_text(
            json.dumps(contract.model_json_schema(), indent=2, sort_keys=True) + "\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="aac")
    sub = parser.add_subparsers(dest="command", required=True)
    contracts = sub.add_parser("contracts", help="Export versioned JSON Schemas")
    contracts.add_argument("--output", type=Path, default=Path("contracts"))
    args = parser.parse_args()
    if args.command == "contracts":
        export_contracts(args.output)


if __name__ == "__main__":
    main()
