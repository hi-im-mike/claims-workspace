const proposalData = {
  "groups": [
    {"name":"Source and evidence","description":"Capture the claim and new documents, index the source, and propose evidence-backed facts.","items":[
      {"type":"legacy.claim.created","kind":"Domain event","producer":"Legacy adapter","consumers":"Workbench, document discovery","trigger":"First report accepted in the legacy system (Jun 1, claim_version 1)","stage":"intake"},
      {"type":"legacy.document.added","kind":"Domain event","producer":"Legacy adapter (change feed or poll)","consumers":"Indexing queue","trigger":"A document appears in the live manifest (Jun 9 clinic note, claim_version 7)","stage":"document"},
      {"type":"document.indexed","kind":"Processing event","producer":"OCR and indexing worker","consumers":"Claim search, readiness checks","trigger":"A versioned document is searchable","stage":"indexing"},
      {"type":"review.fact.proposed","kind":"Model output","producer":"Evidence extraction worker","consumers":"Adjuster review, fact verification","trigger":"Extraction returns candidate facts with page citations","stage":"evidence"}
    ]},
    {"name":"Obligations and actions","description":"Turn verified facts into a deadline, then track human review, approval, and the legacy receipt.","items":[
      {"type":"obligation.calculated","kind":"Domain event","producer":"Rules engine","consumers":"Adjuster queue, supervisor exceptions","trigger":"A versioned rule produces a deadline or review outcome","stage":"rules"},
      {"type":"review.prepared","kind":"Workflow event","producer":"Review orchestrator","consumers":"Adjuster workbench, supervisor queue","trigger":"Evidence and obligation results are available for review","stage":"review"},
      {"type":"review.approved","kind":"Workflow event","producer":"Workbench API","consumers":"Write-back outbox","trigger":"The adjuster approves. Binds draft_sha256 + claim_version. Any edit after this voids the approval.","stage":"writeback"},
      {"type":"legacy.note.appended","kind":"Audit event","producer":"Write-back adapter","consumers":"Claim activity, restricted audit","trigger":"The legacy receipt returns. Carries operation_id and legacy_receipt.","stage":"writeback"},
      {"type":"legacy.note.unconfirmed","kind":"Audit event","producer":"Write-back adapter","consumers":"Reconciliation job","trigger":"A timeout after a possible commit. Reconcile by operation_id before any retry.","stage":"writeback"}
    ]},
    {"name":"Reporting and model evaluation","description":"Track refresh scope, evaluate the shadow model, and publish management metrics.","items":[
      {"type":"fabric.refresh.completed","kind":"Batch event","producer":"Reporting pipeline","consumers":"BI refresh, shadow feature pipeline","trigger":"A historical extract lands with a source watermark (source_through 2026-06-08)","stage":"fabric"},
      {"type":"risk_score.shadow.computed","kind":"Model output","producer":"Shadow scoring job (MLflow)","consumers":"Restricted model QA","trigger":"Point-in-time features produce an evaluation-only score","stage":"risk"},
      {"type":"scorecard.snapshot.published","kind":"Reporting event","producer":"Aggregate reporting job","consumers":"Department scorecard","trigger":"Jurisdiction-level measures are published for a period","stage":"scorecard"}
    ]}
  ],
  "commands": [
    {"name":"append_claim_note","issuer":"Write-back adapter","identity":"Scoped app identity and a stable operation_id","when":"After review.approved. Results in legacy.note.appended, or legacy.note.unconfirmed on a timeout.","stage":"writeback"}
  ],
  "stack": [
    {"layer":"Application and identity","cloud":"React and FastAPI on private Azure Container Apps. Microsoft Entra ID for workforce SSO.","local":"Same app and API on Docker Swarm or your supported container platform. Enterprise OIDC via Entra or local IdP."},
    {"layer":"Legacy and network","cloud":"On-site adapter over private connectivity. The system of record and its files stay behind the legacy boundary.","local":"Same adapter alongside the legacy system over internal TLS. Keep live processing independent of cloud WAN availability."},
    {"layer":"Jobs, state and search","cloud":"RabbitMQ in the private network. Azure Database for PostgreSQL + pgvector for state and claim-scoped search. Approved private object storage for retained artifacts.","local":"RabbitMQ, PostgreSQL + pgvector, and internal object or file storage. Operate local backups and replication."},
    {"layer":"OCR, embeddings and LLM","cloud":"Approved Azure Document Intelligence and model endpoints. Use private connectivity, approved processing locations, and minimized excerpts.","local":"Local OCR and embeddings plus an approved model served on a sized GPU or CPU host. Keep document content and inference on site."},
    {"layer":"Rules, permissions and evals","cloud":"Versioned Python rules, server-enforced claim scope, and replay in CI against cloud models and service contracts.","local":"Same rules, event contracts and authorization checks. Replay against local models and deployment-specific adapters."},
    {"layer":"BI and model operations","cloud":"Fabric and Power BI for scheduled reporting. MLflow for shadow scoring and evaluation. Live exceptions read the workbench API.","local":"Local reporting store, Power BI Report Server if licensed or local BI, and self-hosted MLflow. Optional approved aggregate export to Fabric."},
    {"layer":"Operations and recovery","cloud":"Central metrics, redacted Azure telemetry, managed Postgres recovery, and broker recovery testing.","local":"Local metrics and redacted logs. Budget standby capacity, GPU operations, off-host backup, and recovery drills."}
  ]
};
