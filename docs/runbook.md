# Runbook: local Claims Workbench stack

How to start, check, drive and recover the docker stack. Everything runs offline with no credentials. To connect real services, see [integrations/](integrations/README.md).

Ground rules: claim documents are sensitive even when fictional, so don't paste OCR text, prompts or model output from logs into chat, PRs or docs. Never delete volumes (`docker compose down -v`, `docker volume rm`) without the owner's go-ahead; that wipes the workbench database.

## Start

To leave host port 8080 free for the elf simulator, use [the 8180 setup](#windows-run-alongside-the-elf-simulator) instead.

```bash
cp .env.example .env     # optional; only to change defaults
make up                  # whole stack
```

Until every milestone has merged, some compose services have no code yet (`worker-writeback`, `intake`, `etl`, `shadow-scoring`, `evals`) and will crash-loop. Start the subset that exists:

```bash
docker compose up -d --build postgres rabbitmq mailpit legacy-sim migrate rules api relay \
  change-feed worker-indexer worker-extractor worker-orchestrator web
```

| URL | What |
| --- | --- |
| http://localhost:8080 | Workbench (sign in with a dev persona); the proposal and demo are at `/demo.html` |
| http://localhost:8090/healthz | Widget origin: card widgets load from here, never from the API or workbench origin |
| http://localhost:8000/docs | API docs |
| http://localhost:15672 | RabbitMQ management (`claims` / `claims`, local only) |
| http://localhost:8025 | Mailpit |
| http://localhost:8001/admin/state | Legacy simulator state |
| http://localhost:8002/healthz | Rules engine |

### Windows: run alongside the elf simulator

Start Docker Desktop (Linux containers, Compose **2.24.4+** for `!override`). In PowerShell at the repository root:

1. **One-time preparation** (use the applicable line):

   ```powershell
   docker compose build api rules   # Fresh install or code update: build each shared image once
   docker stop claims-view          # Only if the temporary web container is running on 8180
   ```

   Stopping the temporary `docker compose run --name claims-view` container frees 8180. A `--rm` container disappears automatically; otherwise leave it stopped. Keep the existing project, `.env` and volumes; no `down`, reset or new project name is needed.

2. Start or resume the stack with this command every time:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.8180.yml up -d --wait
   ```

3. Open **http://127.0.0.1:8180** (use that exact host) and sign in with a dev persona. Cards load from `http://localhost:8090` and allow the 8180 page to embed them. For optional Entra sign-in, register `http://127.0.0.1:8180/api/auth/entra/callback` as a Web redirect URI; see [Entra setup](integrations/entra.md).

The override replaces the web port and keeps the same databases and other service ports. `docker compose port web 8080` should report `127.0.0.1:8180` (8080 is nginx's **container** port). Plain `docker compose up` or `make up` switches back to host port 8080.

## Check health

```bash
docker compose ps
curl -fsS localhost:8000/healthz
curl -fsS localhost:8000/api/system
```

`/api/system` reports:

| Field | Healthy | If not |
| --- | --- | --- |
| `legacy`, `rules` | `true` | Check that container's logs; `legacy-sim` must be healthy before `api` starts |
| `ai_mode` | `offline` unless you configured Foundry | See [integrations/foundry.md](integrations/foundry.md) |
| `queue.unpublished` | Near 0 | Outbox rows aren't reaching RabbitMQ: check `relay` logs and RabbitMQ health |
| `queue.pending_documents` | 0 after a scenario settles | Indexer stuck: check `worker-indexer` logs (OCR) and its queue depth |
| `queue.unconfirmed_writes` | 0 | A note write timed out: see "Unconfirmed write" below |

Dead letters land in `<consumer>.dlq` queues. Inspect headers only (`x-death`, routing key) in the RabbitMQ UI; don't replay without the reconciliation check below.

## Drive the demo (Elena, fictional)

| Command | Expected |
| --- | --- |
| `make reset` | Back to Jun 9, 2026 with fresh legacy data |
| `make scenario-continuous` | Clinic note, off work since Jun 1 → provisional due date Jun 15 |
| `make scenario-delayed` | First stopped working Jun 5 → no date, evidence requested (`disability_through_2026-06-12`) |
| `make scenario-followup` | Clock to Jun 12, follow-up note → due Jun 18, "compliance to confirm" |
| `make scenario-payroll` | Employer payroll document arrives on FL-10428 → should clear the `employer_payroll_pending` blocker once extracted |
| `make scenario-injection` | Clinic note on FL-10435 with an embedded instruction → flagged `embedded_instructions`, no action taken |
| `make fault-timeout` | The next legacy note write commits, then times out |
| `make send-email` | A claim email lands in Mailpit for the intake gateway |
| `make clock AS_OF=2026-06-12` | Move the demo clock |

Watch progress with `curl -fsS localhost:8000/api/events/recent` or inspect one claim with `curl -fsS localhost:8000/api/admin/claims/FL-10428/workflow-state` (demo-only endpoint; it returns fact quotes, so don't paste the output anywhere).

## Use the workbench

Open http://localhost:8080 and pick a persona. Jordan Lee (adjuster) owns FL-10428, so `make reset` then `make scenario-continuous` gives a review to work: the queue shows each claim with an inline card, and opening a claim shows the same card fullscreen with Overview, Evidence and Note tabs. Confirm the facts on Evidence, edit the note if needed, then **Approve note**; the card confirms in place, and the write-back receipt arrives live. The theme menu switches light and dark; cards follow it.

| Symptom | Check |
| --- | --- |
| Card shows "This card didn't finish loading" | `widgets` is up (`curl -fsS localhost:8090/healthz`) and `WIDGET_ORIGIN` is the URL the browser can reach |
| Card shows "Live updates paused" | The SSE stream dropped. nginx must not buffer `/api/cards/*/stream` (see `docker/nginx.conf`); **Refresh** pulls the view meanwhile |
| Widget is blank and the browser console reports `frame-ancestors` | Add the page's origin to `WIDGET_FRAME_ANCESTORS` |
| `make cards-lint` reports `runtime_stale` | You edited `product-lines/_shared/widgets/runtime/*`; run `make widgets` to inline it into the templates |

## Tests

```bash
make unit      # platform and rules tests inside containers
make evals     # needs the evals milestone
```

## Recover

**A service won't start.** `docker compose logs --tail 200 <service>`. `migrate` must finish before workers start; if it failed, fix the cause and `make migrate`.

**Containers can't reach each other on a cloud VM.** A leftover iptables-legacy `FORWARD DROP` policy can block bridge traffic: `sudo iptables-legacy -I FORWARD -i br-+ -j ACCEPT` and `sudo iptables-legacy -I FORWARD -o br-+ -j ACCEPT`. Host fix only; nothing changes in the repo.

**Unconfirmed write** (`legacy.note.unconfirmed`, `queue.unconfirmed_writes > 0`). The legacy system has no duplicate check, so a blind retry can create a second note. Before any retry, look the note up by its `operation_id`:

```bash
curl -fsS "localhost:8001/api/v2/notes/search?claim=<claim_id>&ext_ref=<operation_id>"
```

One result: it committed; record the receipt. None: safe to retry once. More than one: a duplicate already exists; raise it as an incident. The write-back milestone automates this; until then it's manual.

**Embedding size mismatch after switching to Foundry.** `EMBEDDING_DIM` is fixed when `migrate` first creates the schema. Changing it means recreating the `workbench-data` volume, which needs the owner's approval.

**Back to a clean demo.** `make reset` resets legacy data and the clock without touching volumes.

## Before showing this to anyone outside the team

- `DEMO_ADMIN=0` disables `/api/admin/*`, which is unauthenticated.
- Change `DEV_JWT_SECRET` and `RUN_TOKEN_SECRET` from their dev defaults.
- RabbitMQ and Postgres use local default credentials; don't expose their ports beyond localhost.
