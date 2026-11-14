"""Create foundation tables and runtime privileges. This revision is immutable."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "systems",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("version", sa.String(100), nullable=False),
        sa.Column("descriptor", pg.JSONB(), nullable=False),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("created_by", "request_key", name="uq_system_request"),
        sa.UniqueConstraint("name", "version", name="uq_system_name_version"),
        schema="app",
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("system_id", sa.Uuid(), sa.ForeignKey("app.systems.id"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column(
            "available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("result", pg.JSONB()),
        sa.Column("error_code", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("created_by", "request_key", name="uq_job_request"),
        sa.CheckConstraint("kind = 'system_snapshot'", name="ck_job_kind"),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')", name="ck_job_status"
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_job_attempts"),
        sa.CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(status <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
            name="ck_job_lease",
        ),
        schema="app",
    )
    op.create_index("ix_job_claim", "jobs", ["status", "available_at", "lease_until"], schema="app")
    op.create_table(
        "domain_events",
        sa.Column("event_no", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("system_id", sa.Uuid(), sa.ForeignKey("app.systems.id"), nullable=False),
        sa.Column("kind", sa.String(80), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("payload", pg.JSONB(), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        schema="app",
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.Uuid(), primary_key=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        schema="app",
    )
    for table in ("jobs", "worker_heartbeats"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON app.{table} TO aac_runtime")
    op.execute("GRANT SELECT, INSERT ON app.systems TO aac_runtime")
    op.execute("GRANT SELECT, INSERT ON app.domain_events TO aac_runtime")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO aac_runtime")
    op.execute("GRANT SELECT ON app.alembic_version TO aac_runtime")


def downgrade() -> None:
    for table in ("domain_events", "jobs", "worker_heartbeats", "systems"):
        op.drop_table(table, schema="app")
