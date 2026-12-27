"""audit table append-only trigger

Revision ID: b2_audit_append_only
Revises: a1044630e60c
"""
from alembic import op

revision = "b2_audit_append_only"
down_revision = "a1044630e60c"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE OR REPLACE FUNCTION praana_audit_block() RETURNS trigger AS $$
    BEGIN RAISE EXCEPTION 'audit_events is append-only'; END; $$ LANGUAGE plpgsql;
    CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION praana_audit_block();
    CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION praana_audit_block();
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS audit_no_update ON audit_events; DROP TRIGGER IF EXISTS audit_no_truncate ON audit_events; DROP FUNCTION IF EXISTS praana_audit_block();")
