"""Lightweight wire contracts; analytics libraries are confined to the tool image."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from ai_act.audit import AuditEvent
from ai_act.contracts import Contract, Digest
from ai_act.signatures import SignedCheckpoint


class RecoveredAudit(Contract):
    events: list[AuditEvent] = Field(min_length=1, max_length=200000)
    frontier: SignedCheckpoint
    scope: Literal["archived_events_only_not_operational_database_restore"]


class ProjectionReport(Contract):
    system_id: UUID
    source_checkpoint_digest: Digest
    source_last_sequence: int = Field(ge=1)
    table: str
    snapshot_id: int
    rows: int = Field(ge=1)
    added_rows: int = Field(ge=0)
    rebuilt: bool
    unchanged: bool
    generated_at: datetime
    tool_versions: dict[str, str]
    authoritative: Literal[False] = False
    original_evidence_deleted: Literal[False] = False
