"""Prepare an idempotent human-review queue through the local operator API."""

import argparse
import json
from collections import Counter
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

from ai_act.dataset import digest, manifest
from ai_act.quality import planned_review_cases

PORT = 18086
CAMPAIGN = "synthetic-holdout-human-review-v1"


def local_request(
    route: str, credential: str, body: dict[str, Any] | None = None, key: str = ""
) -> Any:
    client = HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        client.request(
            "GET" if body is None else "POST",
            route,
            None if body is None else json.dumps(body),
            {
                "Authorization": f"Bearer {credential}",
                "Content-Type": "application/json",
                "Idempotency-Key": key,
            },
        )
        response = client.getresponse()
        if response.status not in {200, 201, 202}:
            raise SystemExit(f"Local campaign API returned HTTP {response.status} at {route}")
        return json.loads(response.read())
    finally:
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enqueue", action="store_true", help="Register and enqueue the campaign")
    parser.add_argument("--status", action="store_true", help="Query the saved campaign job states")
    parser.add_argument("--tokens", type=Path, default=Path(".local/api-tokens.json"))
    parser.add_argument("--receipt", type=Path, default=Path(".local/review-campaign.json"))
    options = parser.parse_args()
    if options.enqueue and options.status:
        parser.error("Use one of --enqueue or --status")

    planned = planned_review_cases()
    report = {
        "scope": CAMPAIGN,
        "inference_source": "synthetic_reference",
        "dataset_digest": manifest()["dataset_digest"],
        "planned_cases": len(planned),
        "by_language": dict(sorted(Counter(case.language for case in planned).items())),
    }
    if options.enqueue or options.status:
        credential = json.loads(options.tokens.read_text())["operator"]
        if local_request("/v1/dataset", credential)["dataset_digest"] != report["dataset_digest"]:
            raise SystemExit("Local dataset digest differs from the campaign plan")
    if options.enqueue:
        namespace = [CAMPAIGN, report["dataset_digest"]]
        system = local_request(
            "/v1/systems",
            credential,
            {
                "name": "Human review of the synthetic holdout",
                "owner": "portfolio",
                "version": "1",
                "components": ["classifier", "reviewer"],
                "control_ids": ["EVAL-15", "HUMAN-14"],
                "intended_purpose": "Evaluate human resolutions on a dedicated synthetic holdout",
            },
            digest(namespace),
        )
        system_id = system["system_id"]
        jobs = {}
        for case in planned:
            job = local_request(
                f"/v1/systems/{system_id}/assessments",
                credential,
                {"case_id": case.case_id, "source": report["inference_source"]},
                digest([*namespace, case.case_id]),
            )
            jobs[case.case_id] = job["job_id"]
        url = f"http://127.0.0.1:{PORT}/review?system_id={system_id}"
        receipt = report | {"system_id": system_id, "review_url": url, "jobs": jobs}
        if options.receipt.exists():
            if json.loads(options.receipt.read_text()) != receipt:
                raise SystemExit("Existing campaign receipt differs from the replayed jobs")
        else:
            with options.receipt.open("x") as output:
                output.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        report |= {"system_id": system_id, "review_url": url, "submitted": len(jobs)}
    if options.status:
        receipt = json.loads(options.receipt.read_text())
        if any(receipt.get(key) != value for key, value in report.items()):
            raise SystemExit("Campaign receipt doesn't match the current plan")
        states: Counter[str] = Counter()
        for job in receipt["jobs"].values():
            view = local_request(f"/v1/jobs/{job}", credential)
            if view["status"] == "succeeded":
                view = local_request(f"/v1/assessments/{job}/review", credential)
            states[view["status"]] += 1
        report |= {"states": dict(states), "review_url": receipt["review_url"]}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
