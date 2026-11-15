"""Create-only S3/R2 I/O. No deletion, credential discovery or overwrite fallback."""

import hashlib
import json
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, SecretStr

from ai_act.audit import AuditError

MAX_OBJECT_BYTES = 70 * 1024 * 1024


class StoreError(AuditError):
    pass


def bytes_digest(body: bytes) -> str:
    return "sha256:" + hashlib.sha256(body).hexdigest()


class ObjectReader(Protocol):
    def get(self, key: str) -> bytes: ...
    def list_keys(self, prefix: str) -> list[str]: ...


class ObjectStore(ObjectReader, Protocol):
    def put_once(self, key: str, body: bytes) -> None: ...


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_key_id: SecretStr
    secret_access_key: SecretStr


class S3Reader:
    def __init__(
        self,
        endpoint: str,
        bucket: str,
        prefix: str,
        credentials_file: Path,
        *,
        allow_http: bool = False,
    ):
        url = urlsplit(endpoint)
        if (
            url.scheme not in ({"http", "https"} if allow_http else {"https"})
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
        ):
            raise StoreError("invalid_object_store_endpoint")
        if not prefix.endswith("/") or prefix.startswith("/") or ".." in prefix:
            raise StoreError("invalid_object_store_prefix")
        try:
            secrets = Credentials.model_validate_json(credentials_file.read_bytes())
        except (OSError, ValueError):
            raise StoreError("object_store_credentials_unavailable") from None
        self.bucket, self.prefix = bucket, prefix
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="auto",
            aws_access_key_id=secrets.access_key_id.get_secret_value(),
            aws_secret_access_key=secrets.secret_access_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def _key(self, key: str) -> str:
        if not key or key.startswith("/") or ".." in key or "\\" in key:
            raise StoreError("invalid_object_key")
        return self.prefix + key

    def get(self, key: str) -> bytes:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self._key(key))
            with response["Body"] as stream:
                body = bytes(stream.read(MAX_OBJECT_BYTES + 1))
            if len(body) > MAX_OBJECT_BYTES:
                raise StoreError("object_too_large")
            return body
        except (BotoCoreError, ClientError):
            raise StoreError("object_store_read_failed") from None

    def list_keys(self, prefix: str) -> list[str]:
        result: list[str] = []
        try:
            for page in self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket,
                Prefix=self._key(prefix),
            ):
                result.extend(item["Key"][len(self.prefix) :] for item in page.get("Contents", []))
                if len(result) > 100000:
                    raise StoreError("object_listing_limit")
        except (BotoCoreError, ClientError):
            raise StoreError("object_store_list_failed") from None
        return sorted(result)


class S3Store(S3Reader):
    def put_once(self, key: str, body: bytes) -> None:
        if len(body) > MAX_OBJECT_BYTES:
            raise StoreError("object_too_large")
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=self._key(key),
                Body=body,
                IfNoneMatch="*",
                ContentType="application/json",
                Metadata={"sha256": bytes_digest(body)},
            )
        except ClientError as error:
            # R2 checks bucket locks before conditional headers; an existing locked
            # object can return 409 ObjectLockedByBucketPolicy instead of 412.
            if error.response.get("Error", {}).get("Code") not in {
                "PreconditionFailed",
                "ConditionalRequestConflict",
                "ObjectLockedByBucketPolicy",
            }:
                raise StoreError("object_store_write_failed") from None
        except BotoCoreError:
            raise StoreError("object_store_write_failed") from None
        if self.get(key) != body:
            raise StoreError("object_readback_mismatch")


def write_credentials(path: Path, access_key: str, secret_key: str) -> None:
    """Local development fixture only; caller creates a private parent directory."""
    import os

    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(descriptor, "w") as file:
        json.dump({"access_key_id": access_key, "secret_access_key": secret_key}, file)
