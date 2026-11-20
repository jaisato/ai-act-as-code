"""Read-only checks and bounded load measurement for this project's local demo."""

import argparse
import hashlib
import http.client
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

PUBLIC = ("/", "/evidence/reference.json", "/evidence/layout.json", "/evidence/archive.json")
RATE = 10


def fetch(path: str, method: str = "GET") -> tuple[int, str, float]:
    started = time.monotonic()
    connection = http.client.HTTPConnection("127.0.0.1", 18087, timeout=3)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        body = response.read(1024 * 1024)
        return response.status, hashlib.sha256(body).hexdigest(), time.monotonic() - started
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=30, choices=[30, 900])
    args = parser.parse_args()
    for path, method, expected in [
        ("/v1/cases", "GET", 404),
        ("/review", "GET", 404),
        ("/health/ready", "GET", 404),
        ("/", "POST", 405),
        ("/evidence/reference.json", "DELETE", 405),
        ("/evidence/reference.json", "HEAD", 200),
    ]:
        if fetch(path, method)[0] != expected:
            raise SystemExit("Static demo route boundary failed")
    checksums = {}
    for path in PUBLIC:
        status, checksum, _ = fetch(path)
        if status != 200:
            raise SystemExit("Static demo public artifact missing")
        checksums[path] = checksum
    started = time.monotonic()

    def check(path: str) -> tuple[bool, float]:
        try:
            status, checksum, elapsed = fetch(path)
            return status == 200 and checksum == checksums[path], elapsed
        except (OSError, http.client.HTTPException):
            return False, 0

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = []
        for index in range(args.seconds * RATE):
            time.sleep(max(0, (started + index / RATE) - time.monotonic()))
            futures.append(pool.submit(check, PUBLIC[index % len(PUBLIC)]))
        results = [future.result() for future in futures]
    elapsed = time.monotonic() - started
    success = sorted(delay * 1000 for ok, delay in results if ok)
    errors = len(results) - len(success)
    print(
        json.dumps(
            {
                "scope": "local_native_docker_static_portfolio",
                "generated_at": datetime.now(UTC).isoformat(),
                "target_rps": RATE,
                "requested_seconds": args.seconds,
                "elapsed_seconds": elapsed,
                "requests": len(results),
                "errors_or_digest_changes": errors,
                "p95_ms": success[math.ceil(len(success) * 0.95) - 1] if success else None,
                "public_artifact_sha256": checksums,
                "read_only_routes_verified": True,
            },
            indent=2,
            sort_keys=True,
        )
    )
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
