"""Read or conservatively extend R2 retention using separate configuration credentials."""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

from ai_act.audit import AuditError


def sufficient(rules: list[dict[str, Any]], prefix: str, days: int) -> bool:
    for rule in rules:
        condition = rule.get("condition", {})
        if rule.get("enabled") is not True or not prefix.startswith(rule.get("prefix") or ""):
            continue
        if condition.get("type") == "Indefinite":
            return True
        if condition.get("type") == "Age" and condition.get("maxAgeSeconds", 0) >= days * 86400:
            return True
    return False


def r2_retention(
    account_id: str,
    bucket: str,
    prefix: str,
    days: int,
    token_file: Path,
    *,
    configure: bool = False,
) -> dict[str, Any]:
    if (
        not re.fullmatch(r"[0-9a-f]{32}", account_id)
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", bucket)
        or not prefix.endswith("/")
        or not 1 <= days <= 36500
    ):
        raise AuditError("invalid_retention_subject")
    try:
        token = token_file.read_text().strip()
        url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/r2/buckets/{bucket}/lock"
        with httpx2.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            headers = {"Authorization": "Bearer " + token}
            result = client.get(url, headers=headers)
            result.raise_for_status()
            data = result.json()
            if data.get("success") is not True:
                raise AuditError("retention_inspection_failed")
            rules = data["result"].get("rules", [])
            if configure and not sufficient(rules, prefix, days):
                from ai_act.dataset import digest

                identifier = "aac-" + digest(prefix)[7:23]
                owned = [rule for rule in rules if rule.get("id") == identifier]
                if owned:
                    raise AuditError("existing_owned_retention_rule_requires_manual_review")
                proposed = rules + [
                    {
                        "id": identifier,
                        "enabled": True,
                        "prefix": prefix,
                        "condition": {"type": "Age", "maxAgeSeconds": days * 86400},
                    }
                ]
                response = client.put(url, headers=headers, json={"rules": proposed})
                response.raise_for_status()
                # Read back actual configuration; never report the proposed body as applied.
                checked = client.get(url, headers=headers)
                checked.raise_for_status()
                body = checked.json()
                if body.get("success") is not True:
                    raise AuditError("retention_configuration_not_confirmed")
                rules = body["result"].get("rules", [])
    except (httpx2.HTTPError, OSError, KeyError, ValueError, TypeError):
        raise AuditError("retention_api_unavailable_or_invalid") from None
    return {
        "account_id": account_id,
        "bucket": bucket,
        "prefix": prefix,
        "minimum_days": days,
        "observed_at": datetime.now(UTC).isoformat(),
        "sufficient": sufficient(rules, prefix, days),
        "rules": rules,
        "administrator_can_remove_locks": True,
        "strict_worm": False,
    }
