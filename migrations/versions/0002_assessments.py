"""Add immutable request inputs for synthetic assessment jobs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002_assessments"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "input_payload", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        schema="app",
    )
    op.drop_constraint("ck_job_kind", "jobs", schema="app")
    op.create_check_constraint(
        "ck_job_kind", "jobs", "kind IN ('system_snapshot','cv_assessment')", schema="app"
    )


def downgrade() -> None:
    # Refuse data-destructive downgrade while assessment history exists.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM app.jobs WHERE kind='cv_assessment') "
        "THEN RAISE EXCEPTION 'assessment history prevents downgrade'; END IF; END $$"
    )
    op.drop_constraint("ck_job_kind", "jobs", schema="app")
    op.create_check_constraint("ck_job_kind", "jobs", "kind = 'system_snapshot'", schema="app")
    op.drop_column("jobs", "input_payload", schema="app")
