"""Live HTTP smoke; reads local tokens, never prints them or request headers."""

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4


def exercise(url: str, tokens_file: Path, before_wait: Callable[[], object] | None = None) -> None:
    if urllib.parse.urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError("HTTP(S) origin required")
    tokens = json.loads(tokens_file.read_text())

    def request(
        path: str, role: str | None = None, body: Any = None, key: str | None = None
    ) -> tuple[int, Any]:
        headers = {"Content-Type": "application/json"}
        if role:
            headers["Authorization"] = "Bearer " + tokens[role]
        if key:
            headers["Idempotency-Key"] = key
        req = urllib.request.Request(  # noqa: S310 - HTTP(S) origin validated above
            url + path, headers=headers, data=None if body is None else json.dumps(body).encode()
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310 - local CLI origin
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    if request("/health/ready")[0] != 200 or request("/v1/systems")[0] != 401:
        raise RuntimeError("readiness/authentication smoke failed")
    body = {
        "name": "Smoke synthetic CV " + uuid4().hex,
        "owner": "portfolio",
        "version": "1",
        "intended_purpose": "Synthetic professional competence demonstration",
        "components": ["registry"],
        "control_ids": ["DOC-11"],
    }
    key = uuid4().hex
    if request("/v1/systems", "auditor", body, key)[0] != 403:
        raise RuntimeError("role isolation smoke failed")
    status, system = request("/v1/systems", "operator", body, key)
    if status != 201:
        raise RuntimeError(f"registration smoke failed: HTTP {status}")
    replay_status, replay = request("/v1/systems", "operator", body, key)
    if replay_status != 200 or replay["system_id"] != system["system_id"]:
        raise RuntimeError("idempotency smoke failed")
    if request("/v1/systems", "operator", body | {"version": "2"}, key)[0] != 409:
        raise RuntimeError("conflicting idempotency smoke failed")
    status, job = request(
        f"/v1/systems/{system['system_id']}/snapshots", "operator", {}, uuid4().hex
    )
    if status != 202:
        raise RuntimeError("enqueue smoke failed")
    if before_wait is not None:
        before_wait()
    for _ in range(60):
        status, result = request(f"/v1/jobs/{job['job_id']}", "auditor")
        if status == 200 and result["status"] == "succeeded":
            if result["result"]["descriptor"] != system["descriptor"]:
                raise RuntimeError("snapshot content smoke failed")
            print(
                "HTTP smoke passed: auth, roles, idempotency, conflict, persisted worker snapshot."
            )
            return
        if result.get("status") == "failed":
            raise RuntimeError("snapshot failed")
        time.sleep(0.5)
    raise RuntimeError("worker did not complete snapshot in time")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:18086")
    parser.add_argument("--tokens", type=Path, default=Path(".local/api-tokens.json"))
    args = parser.parse_args()
    exercise(args.url, args.tokens)
