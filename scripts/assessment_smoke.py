"""Live API → durable job → worker → reference or InferaGate → persisted score."""

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, help="Retain the synthetic assessment for replay")
    args = parser.parse_args()
    token = json.loads(Path(".local/api-tokens.json").read_text())["operator"]
    origin = "http://127.0.0.1:18086"

    def request(path: str, body: dict[str, object] | None = None) -> dict[str, object]:
        req = urllib.request.Request(  # noqa: S310 - fixed loopback origin
            origin + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Idempotency-Key": uuid4().hex,
            },
        )
        with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310
            return json.load(response)

    system = request(
        "/v1/systems",
        {
            "name": "Assessment smoke " + uuid4().hex,
            "owner": "portfolio",
            "version": "1",
            "components": ["extractor", "classifier"],
            "control_ids": ["EVAL-15", "HUMAN-14"],
            "intended_purpose": "Synthetic professional competence review demonstration",
        },
    )
    source = "inferagate_live" if args.live else "synthetic_reference"
    job = request(
        f"/v1/systems/{system['system_id']}/assessments",
        {"case_id": "cv-00000.es", "source": source},
    )
    for _ in range(240):
        result = request(f"/v1/jobs/{job['job_id']}")
        if result["status"] == "succeeded":
            data = result["result"]
            if not isinstance(data, dict) or data["provenance"]["source"] != source:
                raise SystemExit("Wrong assessment provenance")
            if data["review_status"] != "pending" or not data["prediction"]["review_required"]:
                raise SystemExit("Human review guard failed")
            if args.output:
                args.output.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
            print(
                json.dumps(
                    {
                        "source": source,
                        "status": "passed",
                        "job_id": job["job_id"],
                        "model_digest": data["model_digest"],
                        "review_status": "pending",
                    }
                )
            )
            return
        if result["status"] == "failed":
            raise SystemExit("Assessment failed: " + str(result.get("error_code")))
        time.sleep(0.5)
    raise SystemExit("Assessment timed out")


if __name__ == "__main__":
    main()
