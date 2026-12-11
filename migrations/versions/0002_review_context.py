"""Keep the full rule result, mapper provenance (provisional obligations), evidence flags and the fact snapshot each review was prepared from.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        alter table obligations
            add column product_line text,
            add column result jsonb,
            add column rule_versions jsonb not null default '[]',
            add column pack_sha256 text,
            add column provisional boolean not null default true,
            add column mapper text,
            add column provenance jsonb not null default '{}';
        alter table reviews
            add column flags jsonb not null default '[]',
            add column facts_snapshot jsonb not null default '[]',
            add column ai_mode text;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        alter table reviews drop column flags, drop column facts_snapshot, drop column ai_mode;
        alter table obligations drop column product_line, drop column result, drop column rule_versions, drop column pack_sha256,
            drop column provisional, drop column mapper, drop column provenance;
        """
    )
