"""Resolved card versions, keyed by card_sha, so a run that pins card_sha can show the exact card and widget it used.

Revision ID: 0006
Revises: 0002
"""
from alembic import op

revision = "0006"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table card_versions (
            card_sha text primary key,
            card_id text not null,
            product_line text not null,
            workflow text not null,
            jurisdiction jsonb not null default '{}',
            overlays jsonb not null default '[]',
            widget_sha text not null,
            view_schema_sha text not null,
            mapper_sha text,
            skill_shas jsonb not null default '{}',
            resolved jsonb not null,
            registered_at timestamptz not null default now()
        );
        create index card_versions_card_id on card_versions (card_id, registered_at desc);
        """
    )


def downgrade() -> None:
    op.execute("drop table card_versions")
