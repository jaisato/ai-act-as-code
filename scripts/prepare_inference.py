"""Snapshot committed InferaGate source and reuse cached model files read-only."""

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATEWAY_REVISION = "ac0b3cc6b8fcee3c668e9cfe96699dd1f80e76a6"
PYTHON_IMAGE = (
    "python:3.12-slim-bookworm@"
    "sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df"
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--gateway-source", type=Path, default=Path("/home/jasato/projects/inferagate/inferagate")
    )
    parser.add_argument("--model-volume", default="enterprise-hybrid-rag-local_ollama-models")
    parser.add_argument("--model", default="qwen3:4b")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.model_volume):
        raise SystemExit("Expected a Docker named volume")
    docker, git = (shutil.which(name) for name in ("docker", "git"))
    if not docker or not git:
        raise SystemExit("Docker Engine and git are required")
    work = ROOT / ".local/inference"
    work.mkdir(parents=True, exist_ok=True)
    snapshot = work / "gateway-src"
    archive = subprocess.check_output(  # noqa: S603 - explicit immutable commit and paths
        [
            git,
            "-C",
            str(args.gateway_source.resolve()),
            "archive",
            GATEWAY_REVISION,
            "--",
            "pyproject.toml",
            "README.md",
            "src",
        ]
    )
    if snapshot.exists():
        shutil.rmtree(snapshot)
    snapshot.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(snapshot, filter="data")
    shutil.copyfile(ROOT / "integration/inferagate-requirements.txt", work / "requirements.txt")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+", args.model):
        raise SystemExit("Expected a cached model:tag")
    model_path = args.model.replace(":", "/")
    probe = (
        "from pathlib import Path; import hashlib,json; "
        f"p=Path('/cache/models/manifests/registry.ollama.ai/library/{model_path}'); "
        "print(json.dumps({'weights_digest':'sha256:'+hashlib.sha256(p.read_bytes()).hexdigest()}))"
    )
    result = subprocess.run(  # noqa: S603 - fixed image, read-only named-volume probe
        [
            docker,
            "run",
            "--rm",
            "--mount",
            f"type=volume,source={args.model_volume},target=/cache,readonly",
            PYTHON_IMAGE,
            "python",
            "-c",
            probe,
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    weights = json.loads(result.stdout)["weights_digest"]
    token_file = ROOT / ".local/secrets/inferagate_api_key"
    if not token_file.exists():
        descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
        with os.fdopen(descriptor, "w") as file:
            file.write("ig-" + secrets.token_urlsafe(32))
    config = work / "config"
    config.mkdir(exist_ok=True)
    models = {
        "aliases": {
            "p5-extract": {
                "backends": [
                    {
                        "name": "p5-ollama",
                        "base_url": "http://local-ollama:11434/v1",
                        "model": args.model,
                        "timeout": 90,
                        "max_context": 4096,
                    }
                ]
            }
        }
    }
    # JSON is valid YAML, avoiding an additional host dependency.
    (config / "models.yaml").write_text(json.dumps(models, indent=2) + "\n")
    (config / "prices.yaml").write_text(
        json.dumps(
            {
                "prices": {args.model: {"input_eur_per_million": 0, "output_eur_per_million": 0}},
                "default": {"input_eur_per_million": 100, "output_eur_per_million": 100},
            }
        )
        + "\n"
    )
    shutil.copyfile(ROOT / "docker/gateway_start.py", work / "gateway_start.py")
    (work / "runtime.env").write_text(
        f"AAC_OLLAMA_MODELS_VOLUME={args.model_volume}\nAAC_LLM_EXPECTED_MODEL={args.model}\n"
        f"AAC_LLM_WEIGHTS_DIGEST={weights}\n"
    )
    receipt = {
        "gateway_revision": GATEWAY_REVISION,
        "source_archive_digest": "sha256:" + hashlib.sha256(archive).hexdigest(),
        "requirements_digest": "sha256:"
        + hashlib.sha256((work / "requirements.txt").read_bytes()).hexdigest(),
        "model": args.model,
        "weights_digest": weights,
        "model_cache_read_only": True,
        "paid_provider_credentials": False,
    }
    (work / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("Isolated inference source/configuration prepared; no credentials displayed.")


if __name__ == "__main__":
    main()
