"""Workbench schema: workflow state, outbox/inbox, claim-scoped search, restricted audit.

Revision ID: 0001
Revises:
"""
import os

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    dim = int(os.environ.get("EMBEDDING_DIM", "1536"))
    op.execute("create extension if not exists vector")
    op.execute(
        """
        create table demo_clock (id int primary key check (id = 1), as_of date not null);

        create table change_feed_cursor (
            source text primary key, cursor text, updated_at timestamptz default now()
        );

        create table outbox (
            id bigserial primary key,
            event_id text not null unique,
            event_type text not null,
            subject_ref text not null,
            correlation_id text not null,
            envelope jsonb not null,
            created_at timestamptz not null default now(),
            published_at timestamptz
        );
        create index outbox_unpublished on outbox (id) where published_at is null;
        create index outbox_subject on outbox (subject_ref);

        create table inbox (
            consumer text not null,
            event_id text not null,
            processed_at timestamptz not null default now(),
            primary key (consumer, event_id)
        );

        create table documents (
            document_id text primary key,
            claim_id text not null,
            client_id text not null,
            doc_type text not null,
            filename text not null,
            claim_version int not null,
            status text not null default 'discovered',
            pages int,
            indexed_at timestamptz
        );
        create index documents_claim on documents (claim_id);
        """
    )
    op.execute(
        f"""
        create table document_chunks (
            id bigserial primary key,
            document_id text not null references documents (document_id),
            claim_id text not null,
            client_id text not null,
            page int not null,
            chunk_index int not null,
            content text not null,
            tsv tsvector generated always as (to_tsvector('english', content)) stored,
            embedding vector({dim}),
            unique (document_id, page, chunk_index)
        );
        create index document_chunks_scope on document_chunks (client_id, claim_id);
        create index document_chunks_tsv on document_chunks using gin (tsv);
        """
    )
    op.execute(
        """
        create table facts (
            fact_id text primary key,
            claim_id text not null,
            document_id text,
            name text not null,
            value jsonb,
            page int,
            quote text,
            confidence real not null default 1.0,
            source text not null default 'model',
            status text not null default 'proposed',
            verified_by text,
            verified_at timestamptz,
            created_at timestamptz not null default now(),
            superseded_at timestamptz
        );
        create index facts_claim on facts (claim_id) where superseded_at is null;

        create table obligations (
            obligation_id text primary key,
            claim_id text not null,
            workflow text not null,
            rule_id text not null,
            rule_version text not null,
            branch text,
            first_payment_due date,
            needs jsonb not null default '[]',
            blockers jsonb not null default '[]',
            labels jsonb not null default '[]',
            inputs jsonb not null,
            inputs_sha256 text not null,
            trace jsonb,
            claim_version int not null,
            created_at timestamptz not null default now(),
            superseded_at timestamptz
        );
        create index obligations_claim on obligations (claim_id) where superseded_at is null;

        create table reviews (
            review_id text primary key,
            claim_id text not null,
            product_line text not null,
            workflow text not null,
            claim_version int not null,
            obligation_id text references obligations (obligation_id),
            status text not null default 'prepared',
            draft text not null,
            draft_sha256 text not null,
            prepared_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );
        create index reviews_claim on reviews (claim_id);

        create table approvals (
            approval_id text primary key,
            review_id text not null references reviews (review_id),
            claim_id text not null,
            approved_by text not null,
            draft_sha256 text not null,
            claim_version int not null,
            approved_at timestamptz not null default now(),
            voided_at timestamptz,
            void_reason text
        );

        create table writeback_operations (
            operation_id text primary key,
            review_id text not null references reviews (review_id),
            approval_id text not null references approvals (approval_id),
            claim_id text not null,
            claim_version int not null,
            draft_sha256 text not null,
            status text not null default 'pending',
            attempts int not null default 0,
            legacy_receipt text,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );

        create table assignments (
            claim_id text primary key,
            adjuster text not null,
            assigned_by text not null,
            assigned_at timestamptz not null default now()
        );

        create table followups (
            followup_id text primary key,
            claim_id text not null,
            due date not null,
            reason text not null,
            created_by text not null,
            created_at timestamptz not null default now()
        );

        create table access_grants (
            grant_id text primary key,
            principal text not null,
            claim_id text not null,
            granted_by text not null,
            expires_at timestamptz not null
        );

        create table intake_items (
            intake_id text primary key,
            source text not null,
            external_id text not null,
            received_at timestamptz not null,
            sender text not null,
            subject text not null,
            body text not null,
            attachments jsonb not null default '[]',
            product_line text,
            matched_claim_id text,
            classification jsonb,
            status text not null default 'received',
            created_at timestamptz not null default now(),
            unique (source, external_id)
        );

        create table intake_cursors (
            source text primary key, cursor text, updated_at timestamptz default now()
        );

        create table rule_packs (
            product_line text not null,
            pack_version text not null,
            sha256 text not null,
            pack jsonb not null,
            published_by text not null,
            published_at timestamptz not null default now(),
            primary key (product_line, pack_version)
        );

        create schema audit;
        create table audit.entries (
            id bigserial primary key,
            at timestamptz not null default now(),
            actor text not null,
            action text not null,
            claim_id text,
            detail jsonb not null default '{}'
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop schema audit cascade;
        drop table if exists rule_packs, intake_cursors, intake_items, access_grants, followups,
            assignments, writeback_operations, approvals, reviews, obligations, facts,
            document_chunks, documents, inbox, outbox, change_feed_cursor, demo_clock cascade;
        """
    )
