import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from botocore.stub import Stubber

from ai_act import retention
from ai_act.audit import AuditError
from ai_act.object_store import S3Store, StoreError, bytes_digest
from ai_act.retention import r2_retention, sufficient


@pytest.mark.parametrize(
    "code", ["PreconditionFailed", "ConditionalRequestConflict", "ObjectLockedByBucketPolicy"]
)
def test_create_once_retry_reads_back_existing_bytes(tmp_path: Path, code: str) -> None:
    credential = tmp_path / "credential.json"
    credential.write_text(
        json.dumps({"access_key_id": "unit-fixture", "secret_access_key": "unit-fixture"})
    )
    store = S3Store("https://example.invalid", "unit-bucket", "originals/", credential)
    body = b"retained synthetic bytes"
    with Stubber(store.client) as stub:
        stub.add_client_error(
            "put_object",
            service_error_code=code,
            http_status_code=409,
            expected_params={
                "Bucket": "unit-bucket",
                "Key": "originals/test.json",
                "Body": body,
                "IfNoneMatch": "*",
                "ContentType": "application/json",
                "Metadata": {"sha256": bytes_digest(body)},
            },
        )
        stub.add_response(
            "get_object",
            {"Body": io.BytesIO(body)},
            {"Bucket": "unit-bucket", "Key": "originals/test.json"},
        )
        store.put_once("test.json", body)
        stub.assert_no_pending_responses()


def test_write_error_has_no_unconditional_overwrite_fallback(tmp_path: Path) -> None:
    credential = tmp_path / "credential.json"
    credential.write_text(
        json.dumps({"access_key_id": "unit-fixture", "secret_access_key": "unit-fixture"})
    )
    store = S3Store("https://example.invalid", "unit-bucket", "originals/", credential)
    with Stubber(store.client) as stub:
        stub.add_client_error("put_object", service_error_code="AccessDenied", http_status_code=403)
        with pytest.raises(StoreError, match="write_failed"):
            store.put_once("test.json", b"fixture")
        stub.assert_no_pending_responses()


@pytest.mark.parametrize(
    "rules,expected",
    [
        (
            [
                {
                    "enabled": True,
                    "prefix": "originals/",
                    "condition": {"type": "Age", "maxAgeSeconds": 365 * 86400},
                }
            ],
            True,
        ),
        (
            [{"enabled": True, "prefix": "originals/other/", "condition": {"type": "Indefinite"}}],
            False,
        ),
        ([{"enabled": False, "condition": {"type": "Indefinite"}}], False),
        ([{"enabled": True, "condition": {"type": "Date", "date": "2099-01-01"}}], False),
        (
            [{"enabled": True, "prefix": "", "condition": {"type": "Age", "maxAgeSeconds": 86400}}],
            False,
        ),
    ],
)
def test_retention_matches_prefix_and_minimum_duration(rules: list[dict], expected: bool) -> None:
    assert sufficient(rules, "originals/systems/", 365) is expected


def test_r2_config_preserves_other_rules_and_reads_back_actual_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = tmp_path / "token"
    token.write_text("unit-fixture")
    rules = [
        {
            "id": "existing-other",
            "enabled": True,
            "prefix": "other/",
            "condition": {"type": "Indefinite"},
        }
    ]
    calls = []
    client = httpx2.Client

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.method)
        if request.method == "PUT":
            proposed = json.loads(request.content)["rules"]
            assert proposed[0] == rules[0]
            rules[:] = proposed
        return httpx2.Response(200, json={"success": True, "result": {"rules": rules}})

    monkeypatch.setattr(
        retention.httpx2,
        "Client",
        lambda **kw: client(transport=httpx2.MockTransport(handler), **kw),
    )
    report = r2_retention("a" * 32, "unit-bucket", "originals/", 365, token, configure=True)
    assert report["sufficient"] and report["administrator_can_remove_locks"]
    assert not report["strict_worm"] and calls == ["GET", "PUT", "GET"]


def test_nonprivate_key_generation_directory_is_rejected(tmp_path: Path) -> None:
    from ai_act.signatures import generate_key

    tmp_path.chmod(0o755)
    with pytest.raises(AuditError, match="directory_must_be_private"):
        generate_key(tmp_path / "private", tmp_path / "trust")
    assert not (tmp_path / "private").exists()


@pytest.mark.parametrize("problem", [None, "stale", "account", "short", "prefix"])
def test_production_requires_recent_retention_for_both_buckets(
    tmp_path: Path,
    problem: str | None,
) -> None:
    from ai_act.archive_runtime import ArchiveSettings

    account = "a" * 32
    paths = []
    for bucket, prefix in [("originals-bucket", "originals/"), ("checkpoint-bucket", "anchors/")]:
        report = {
            "account_id": "b" * 32 if problem == "account" else account,
            "bucket": bucket,
            "prefix": prefix,
            "observed_at": (
                datetime.now(UTC) - timedelta(days=2 if problem == "stale" else 0)
            ).isoformat(),
            "rules": [
                {
                    "enabled": True,
                    "prefix": "different/" if problem == "prefix" else prefix,
                    "condition": {
                        "type": "Age",
                        "maxAgeSeconds": (1 if problem == "short" else 365) * 86400,
                    },
                }
            ],
        }
        path = tmp_path / (bucket + ".json")
        path.write_text(json.dumps(report))
        paths.append(path)
    settings = ArchiveSettings(
        endpoint=f"https://{account}.r2.cloudflarestorage.com",
        bucket="originals-bucket",
        checkpoint_endpoint=f"https://{account}.r2.cloudflarestorage.com",
        checkpoint_bucket="checkpoint-bucket",
        retention_report_file=paths[0],
        checkpoint_retention_report_file=paths[1],
    )
    if problem:
        with pytest.raises(AuditError, match="retention_not_current_or_sufficient"):
            settings.verify_retention()
    else:
        settings.verify_retention()


def test_recovery_reader_needs_no_write_retention_or_checkpoint_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_act.archive_runtime import RecoverySettings

    monkeypatch.delenv("AAC_ARCHIVE_CHECKPOINT_ENDPOINT", raising=False)
    monkeypatch.delenv("AAC_ARCHIVE_CHECKPOINT_BUCKET", raising=False)
    credential = tmp_path / "reader.json"
    credential.write_text(
        json.dumps({"access_key_id": "read-only-fixture", "secret_access_key": "read-only-fixture"})
    )
    settings = RecoverySettings(
        endpoint="https://example.invalid", bucket="unit-bucket", credentials_file=credential
    )
    reader = settings.reader("production")
    assert not hasattr(reader, "put_once")
    with Stubber(reader.client) as stub:
        stub.add_response(
            "list_objects_v2",
            {"Contents": []},
            {"Bucket": "unit-bucket", "Prefix": "originals/systems/"},
        )
        assert reader.list_keys("systems/") == []


def test_production_detects_same_credential_identity_despite_json_formatting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_act.archive_runtime import ArchiveSettings
    from ai_act.object_store import Credentials

    credentials = {"access_key_id": "fixture-same-key", "secret_access_key": "fixture-same-secret"}
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_text(json.dumps(credentials))
    second.write_text(json.dumps(credentials, indent=4))
    assert Credentials.model_validate_json(first.read_bytes()) == Credentials.model_validate_json(
        second.read_bytes()
    )
    config = ArchiveSettings(
        endpoint="https://example.invalid",
        bucket="originals",
        checkpoint_endpoint="https://other.invalid",
        checkpoint_bucket="anchors",
        credentials_file=first,
        checkpoint_credentials_file=second,
    )
    monkeypatch.setattr(ArchiveSettings, "verify_retention", lambda _: None)
    with pytest.raises(AuditError, match="separate_bucket_and_credentials"):
        config.stores("production")
