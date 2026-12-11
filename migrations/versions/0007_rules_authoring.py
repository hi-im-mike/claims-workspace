"""Rules authoring: AI drafts, change sets with two-person approval, signed immutable publish records, and the de-identified evaluation log behind the impact diff.

Revision ID: 0007
Revises: 0002
"""
from alembic import op

revision = "0007"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        alter table rule_packs
            add column if not exists effective_from date,
            add column if not exists effective_to date,
            add column if not exists changeset_id text,
            add column if not exists record jsonb;

        create or replace function rule_packs_immutable() returns trigger language plpgsql as $$
        begin
            raise exception 'published rule packs are immutable; publish a new pack_version instead';
        end $$;
        create trigger rule_packs_no_update before update or delete on rule_packs
            for each row execute function rule_packs_immutable();

        create table rule_changesets (
            changeset_id text primary key,
            product_line text not null,
            status text not null,
            sha256 text not null,
            requested_by text not null,
            body jsonb not null,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );

        create table rule_evaluation_log (
            id bigserial primary key,
            product_line text not null,
            pack_version text not null,
            inputs_sha256 text not null,
            request jsonb not null,
            evaluated_at timestamptz not null default now()
        );
        create index rule_evaluation_log_recent on rule_evaluation_log (product_line, evaluated_at);

        create table rule_drafts (
            draft_id text primary key,
            product_line text not null,
            status text not null,
            requested_by text not null,
            title text not null,
            body jsonb not null,
            patch text not null,
            changeset_id text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop table if exists rule_drafts, rule_evaluation_log, rule_changesets;
        drop trigger if exists rule_packs_no_update on rule_packs;
        drop function if exists rule_packs_immutable();
        alter table rule_packs drop column if exists effective_from, drop column if exists effective_to,
            drop column if exists changeset_id, drop column if exists record;
        """
    )
