"""Identity and authorization: grant reasons, run-token revocation, widget correlation IDs.

Revision ID: 0004
Revises: 0002
"""
from alembic import op

revision = "0004"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        alter table assignments add column if not exists reason text;
        alter table access_grants
            add column if not exists reason text,
            add column if not exists created_at timestamptz not null default now(),
            add column if not exists revoked_at timestamptz;
        create index if not exists access_grants_lookup on access_grants (principal, claim_id)
            where revoked_at is null;

        create table run_token_revocations (
            id bigserial primary key,
            run_id text,
            jti text,
            claim_id text,
            user_acting_only boolean not null default false,
            reason text not null,
            revoked_at timestamptz not null default now(),
            check (run_id is not null or jti is not null or claim_id is not null)
        );
        create index run_token_revocations_run on run_token_revocations (run_id) where run_id is not null;
        create index run_token_revocations_jti on run_token_revocations (jti) where jti is not null;
        create index run_token_revocations_claim on run_token_revocations (claim_id) where claim_id is not null;

        create table widget_correlations (
            correlation_id text primary key,
            run_id text not null,
            claim_id text not null,
            card_sha text not null,
            audience text not null check (audience in ('workbench', 'teams')),
            subject text,
            conversation_id text,
            actions jsonb not null default '[]',
            expires_at timestamptz not null,
            created_at timestamptz not null default now(),
            revoked_at timestamptz,
            check ((audience = 'workbench' and subject is not null)
                   or (audience = 'teams' and conversation_id is not null))
        );
        create index widget_correlations_run on widget_correlations (run_id);
        create index widget_correlations_claim on widget_correlations (claim_id) where revoked_at is null;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop table if exists widget_correlations, run_token_revocations;
        drop index if exists access_grants_lookup;
        alter table access_grants drop column if exists revoked_at, drop column if exists created_at,
            drop column if exists reason;
        alter table assignments drop column if exists reason;
        """
    )
