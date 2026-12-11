"""Review orchestration: runs, steps, HITL checkpoints, model-call cache, widget action dedupe, and
write-back reconciliation state.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table review_run (
            run_id text primary key,
            tenant_id text not null,
            claim_id text not null,
            workflow_id text not null,
            card_id text not null,
            card_sha text not null,
            mapper text,
            rule_pack_version text,
            claim_version int not null,
            status text not null default 'pending',
            current_step text,
            correlation_id text not null,
            budget_used int not null default 0,
            review_id text,
            superseded_by text,
            error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            check (status in ('pending', 'running', 'waiting_human', 'waiting_event', 'completed', 'superseded', 'failed'))
        );
        -- One active run per claim workflow; terminal runs stay for audit.
        create unique index review_run_one_active on review_run (claim_id, workflow_id)
            where status in ('pending', 'running', 'waiting_human', 'waiting_event');
        create index review_run_claim on review_run (claim_id, created_at desc);

        create table run_step (
            run_id text not null references review_run (run_id),
            step_id text not null,
            attempt int not null default 1,
            step_key text not null,
            status text not null default 'running',
            input_ref jsonb not null default '{}',
            output_ref jsonb not null default '{}',
            model_tier text,
            cache_hit boolean not null default false,
            reused_from text,
            error_class text,
            started_at timestamptz not null default clock_timestamp(),
            finished_at timestamptz,
            primary key (run_id, step_id, attempt)
        );
        create index run_step_key on run_step (step_key) where status = 'completed';

        create table checkpoint (
            checkpoint_id text primary key,
            run_id text not null references review_run (run_id),
            claim_id text not null,
            kind text not null,
            payload_ref jsonb not null default '{}',
            required_role text not null,
            due_at timestamptz,
            status text not null default 'open',
            resolved_by text,
            resolution text,
            created_at timestamptz not null default now(),
            resolved_at timestamptz,
            check (status in ('open', 'resolved', 'voided'))
        );
        create unique index checkpoint_one_open on checkpoint (run_id, kind) where status = 'open';
        create index checkpoint_claim on checkpoint (claim_id) where status = 'open';

        create table model_call_cache (
            cache_key text primary key,
            task text not null,
            tier text not null,
            deployment text not null,
            response text not null,
            hits int not null default 0,
            created_at timestamptz not null default now()
        );

        create table action_ids (
            action_id text not null,
            principal text not null,
            action text not null,
            claim_id text not null,
            request_sha256 text not null,
            status_code int not null,
            response jsonb not null,
            created_at timestamptz not null default now(),
            primary key (principal, action_id)
        );

        alter table reviews
            add column run_id text,
            add column edited_by text,
            add column edited_at timestamptz;
        alter table approvals
            add column run_id text,
            add column operation_id text,
            add column action_id text;
        create unique index approvals_one_live on approvals (review_id) where voided_at is null;
        alter table writeback_operations
            add column run_id text,
            add column next_attempt_at timestamptz not null default now(),
            add column claimed_at timestamptz,
            add column reconciled boolean not null default false,
            add column confirmed_at timestamptz;
        create index writeback_due on writeback_operations (next_attempt_at)
            where status in ('pending', 'unconfirmed', 'in_flight');
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop index if exists writeback_due;
        alter table writeback_operations drop column run_id, drop column next_attempt_at, drop column claimed_at,
            drop column reconciled, drop column confirmed_at;
        drop index if exists approvals_one_live;
        alter table approvals drop column run_id, drop column operation_id, drop column action_id;
        alter table reviews drop column run_id, drop column edited_by, drop column edited_at;
        drop table if exists action_ids, model_call_cache, checkpoint, run_step, review_run cascade;
        """
    )
