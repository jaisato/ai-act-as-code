"""Native local MinIO fixture provisioning only. Never used against real R2."""

import time
from contextlib import suppress
from pathlib import Path

import httpx2
from botocore.exceptions import ClientError

from ai_act.object_store import S3Store


def main() -> None:
    origin = "http://archive-store:9000"
    ready = False
    with httpx2.Client(timeout=2, trust_env=False) as client:
        for _ in range(60):
            with suppress(httpx2.HTTPError):
                ready = client.get(origin + "/minio/health/ready").status_code == 200
            if ready:
                break
            time.sleep(1)
    if not ready:
        raise SystemExit("local_archive_store_not_ready")
    for bucket in ("aac-originals", "aac-checkpoints"):
        store = S3Store(
            origin, bucket, "fixture/", Path("/run/secrets/archive_credentials"), allow_http=True
        )
        try:
            store.client.head_bucket(Bucket=bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] not in {"404", "NoSuchBucket"}:
                raise SystemExit("local_archive_fixture_bucket_check_failed") from None
            store.client.create_bucket(Bucket=bucket)
    print("Local S3 fixture ready: distinct original/checkpoint buckets; R2 is not verified.")


if __name__ == "__main__":
    main()
