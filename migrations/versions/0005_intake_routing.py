"""Intake routing: thread reference, routing target, classification attempts and the triage queue index.

Revision ID: 0005
Revises: 0002
"""
from alembic import op

revision = "0005"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        alter table intake_items
            add column thread_ref text,
            add column routed_to text,
            add column classified_at timestamptz,
            add column classified_by text,
            add column attempts integer not null default 0,
            add column last_error text;
        create index intake_items_status_received on intake_items (status, received_at);
        create index intake_items_matched_claim on intake_items (matched_claim_id) where matched_claim_id is not null;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop index if exists intake_items_matched_claim;
        drop index if exists intake_items_status_received;
        alter table intake_items
            drop column thread_ref, drop column routed_to, drop column classified_at,
            drop column classified_by, drop column attempts, drop column last_error;
        """
    )
