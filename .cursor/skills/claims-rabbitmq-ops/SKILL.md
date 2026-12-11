---
name: claims-rabbitmq-ops
description: Inspect and operate the Claims Workbench RabbitMQ broker (queues, exchanges, bindings, dead letters, consumers) through the rabbitmq MCP server or rabbitmqctl. Use when messages back up, a consumer stops, a dead-letter queue fills, or you need to check the topology the workers expect.
---

# Claims Workbench RabbitMQ operations

## Ground rules

- Queues carry references (claim id, document id, operation id, hashes), never claim text. If you see claim text in a message body, stop and flag it as a control failure; do not copy it anywhere.
- The `rabbitmq` MCP server in `.cursor/mcp.json` starts read-only (no `--allow-mutative-tools`). Keep it that way for routine work.
- Never purge a queue, delete a queue or exchange, or republish dead letters without the user's explicit go-ahead in this conversation. A redelivered `legacy.note.*` message can create a duplicate claim note; reconciliation comes before any retry.

## Connect

The server reads `CLAIMS_RABBITMQ_AMQP_URL` (for example `amqp://<user>:<password>@localhost:5672/<vhost>`, percent-encoded). Set it in your shell; never write it into a file in the repo. If the variable is unset, call the server's `connect` tool with values the user provides.

## Read-only checks (MCP v4 tool names)

| Question | Tool call |
| --- | --- |
| Is the broker healthy? | `health` |
| Which queues are backing up? | `find_queues` or `queues(action="list")`, sort by `messages_ready` |
| Who is consuming? | `connections(action="list")`, `queues(action="get", ...)` for consumer count |
| Does topology match what workers declare? | `exchanges(action="list")`, `entities(...)` for bindings |
| Policies (DLX, TTL, max-length) | `policies(action="list")` |

Equivalent CLI inside the container: `rabbitmqctl list_queues name messages_ready messages_unacknowledged consumers`.

## Dead letters

1. Count messages in the DLQ and read only the headers (`x-death`, `x-first-death-reason`, routing key).
2. Group by reason (`rejected`, `expired`, `maxlen`) and by routing key.
3. Map each group to the owning worker and look at that worker's logs (see `claims-stack-docker`).
4. Propose a fix and a replay plan; replay only after the user approves and after any write-back operation has been reconciled by `operation_id`.

## Mutations

If the user approves a change, restart the server with `--allow-mutative-tools` for that session only, make the single change, and restart it read-only again.
