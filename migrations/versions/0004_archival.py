"""Durable signed export outbox, owned by a separated archive database role."""

import sqlalchemy as sa
from alembic import op

revision = "0004_archival"
down_revision = "0003_audit_chain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "archive_batches",
        sa.Column("batch_id", sa.Uuid(), primary_key=True),
        sa.Column("system_id", sa.Uuid(), sa.ForeignKey("app.systems.id"), nullable=False),
        sa.Column("first_sequence", sa.BigInteger(), nullable=False),
        sa.Column("last_sequence", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_digest", sa.String(71), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(80)),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("system_id", "first_sequence", name="uq_archive_start"),
        sa.CheckConstraint("status IN ('pending','verified')", name="ck_archive_status"),
        sa.CheckConstraint(
            "first_sequence > 0 AND last_sequence >= first_sequence", name="ck_archive_range"
        ),
        schema="app",
    )
    op.execute(
        "GRANT SELECT ON app.systems, app.domain_events, app.alembic_version TO aac_archiver"
    )
    op.execute(
        "GRANT SELECT,INSERT,UPDATE ON app.archive_batches, app.worker_heartbeats TO aac_archiver"
    )
    op.execute("GRANT SELECT ON app.archive_batches TO aac_runtime")


def downgrade() -> None:
    raise RuntimeError("archive downgrade would discard recovery state")
