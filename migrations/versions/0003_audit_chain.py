"""Backfill legacy events explicitly, then enforce native canonical hash chaining."""

import sqlalchemy as sa
from alembic import op

from ai_act.audit import GENESIS, AuditBody, encoded, event_hash

revision = "0003_audit_chain"
down_revision = "0002_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, kind in (
        ("system_seq", sa.BigInteger()),
        ("previous_hash", sa.String(71)),
        ("event_hash", sa.String(71)),
        ("origin", sa.String(20)),
        ("canonical_record", sa.Text()),
    ):
        op.add_column("domain_events", sa.Column(name, kind), schema="app")
    connection = op.get_bind()
    tails: dict[str, tuple[int, str]] = {}
    rows = connection.execute(
        sa.text("SELECT * FROM app.domain_events ORDER BY system_id,event_no")
    ).mappings()
    for row in rows:
        sequence, previous = tails.get(str(row["system_id"]), (0, GENESIS))
        body = AuditBody(
            event_id=row["event_id"],
            system_id=row["system_id"],
            sequence=sequence + 1,
            occurred_at=row["occurred_at"],
            kind=row["kind"],
            actor=row["actor"],
            payload=row["payload"],
            previous_hash=previous,
            origin="legacy_backfill",
        )
        fingerprint = event_hash(body)
        connection.execute(
            sa.text(
                "UPDATE app.domain_events SET system_seq=:sequence,previous_hash=:previous,"
                "event_hash=:hash,origin='legacy_backfill',canonical_record=:record "
                "WHERE event_no=:event_no"
            ),
            {
                "sequence": body.sequence,
                "previous": previous,
                "hash": fingerprint,
                "record": encoded(body).decode(),
                "event_no": row["event_no"],
            },
        )
        tails[str(body.system_id)] = (body.sequence, fingerprint)
    for name in ("system_seq", "previous_hash", "event_hash", "origin", "canonical_record"):
        op.alter_column("domain_events", name, nullable=False, schema="app")
    op.create_unique_constraint(
        "uq_audit_system_sequence", "domain_events", ["system_id", "system_seq"], schema="app"
    )
    op.create_check_constraint("ck_audit_sequence", "domain_events", "system_seq > 0", schema="app")
    op.create_check_constraint(
        "ck_audit_size", "domain_events", "octet_length(canonical_record) <= 262144", schema="app"
    )
    op.execute("""
        CREATE FUNCTION app.enforce_audit_chain() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, app AS $$
        DECLARE tail_sequence bigint; tail_hash text; expected jsonb;
        BEGIN
          PERFORM pg_advisory_xact_lock(hashtextextended(NEW.system_id::text, 0));
          SELECT system_seq,event_hash INTO tail_sequence,tail_hash
            FROM app.domain_events WHERE system_id=NEW.system_id
            ORDER BY system_seq DESC LIMIT 1;
          IF NEW.system_seq <> COALESCE(tail_sequence,0)+1 OR
             NEW.previous_hash <> COALESCE(tail_hash,'sha256:'||repeat('0',64)) OR
             NEW.origin <> 'native' THEN
            RAISE EXCEPTION 'audit_sequence_or_origin_invalid';
          END IF;
          expected := jsonb_build_object(
            'schema_version',1,'event_id',NEW.event_id::text,'system_id',NEW.system_id::text,
            'sequence',NEW.system_seq,'previous_hash',NEW.previous_hash,'origin',NEW.origin,
            'occurred_at',to_char(NEW.occurred_at AT TIME ZONE 'UTC',
                                'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
            'kind',NEW.kind,'actor',NEW.actor,'payload',NEW.payload);
          IF NEW.canonical_record::jsonb IS DISTINCT FROM expected THEN
            RAISE EXCEPTION 'audit_record_mismatch';
          END IF;
          NEW.event_hash := 'sha256:'||encode(sha256(convert_to(
            'ai-act/audit/v1'||chr(10)||NEW.canonical_record,'UTF8')),'hex');
          RETURN NEW;
        END $$;
        CREATE TRIGGER audit_chain_before_insert BEFORE INSERT ON app.domain_events
          FOR EACH ROW EXECUTE FUNCTION app.enforce_audit_chain();
    """)


def downgrade() -> None:
    raise RuntimeError("audit chain downgrade would discard integrity history")
