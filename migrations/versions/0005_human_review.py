"""Persist append-only reviewer decisions without rewriting proposals."""

import sqlalchemy as sa
from alembic import op

revision = "0005_human_review"
down_revision = "0004_archival"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assessment_reviews",
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("app.jobs.id"), primary_key=True),
        sa.Column("reviewer", sa.String(100), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("request_digest", sa.String(71), nullable=False),
        sa.Column("proposal_digest", sa.String(71), nullable=False),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.UniqueConstraint("reviewer", "request_key", name="uq_review_request"),
        sa.CheckConstraint(
            "decision IN ('prioritize_review','standard_review','insufficient_evidence')",
            name="ck_review_decision",
        ),
        sa.CheckConstraint("char_length(reason) BETWEEN 10 AND 2000", name="ck_review_reason"),
        schema="app",
    )
    op.execute("GRANT SELECT, INSERT ON app.assessment_reviews TO aac_runtime")


def downgrade() -> None:
    raise RuntimeError("review downgrade would discard human decision history")
