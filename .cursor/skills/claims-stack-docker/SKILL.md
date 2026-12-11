---
name: claims-stack-docker
description: Run, inspect, and troubleshoot the local Claims Workbench Docker stack (Postgres + pgvector, RabbitMQ, AI gateway, app containers). Use when starting or stopping the stack, reading container logs, checking health, or debugging a service that will not come up.
---

# Claims Workbench Docker stack

## Ground rules

- Claim documents are sensitive even when fictional. Never paste container logs that contain claim text, OCR output, prompts, or model responses into chat, PRs, or docs. Summarize instead.
- Never run `docker compose down -v`, `docker volume rm`, `docker system prune`, or anything that deletes the Postgres volume without the user's explicit go-ahead in this conversation.
- Never print `.env` or secret values. Refer to variables by name.

## Discover before acting

The compose file and service names belong to the main build and can change. Discover them instead of assuming:

```bash
docker compose ls
docker compose config --services
docker compose ps --format 'table {{.Service}}\t{{.State}}\t{{.Health}}\t{{.Ports}}'
```

## Common tasks

| Task | Command |
| --- | --- |
| Start detached | `docker compose up -d --wait` |
| Rebuild one service | `docker compose up -d --build <service>` |
| Tail logs | `docker compose logs --tail 200 <service>` |
| Restart one service | `docker compose restart <service>` |
| Stop, keep data | `docker compose down` |
| Shell into a service | `docker compose exec <service> sh` |

## Health checks

- Postgres: `docker compose exec <postgres-service> pg_isready` and `psql -c "select extname, extversion from pg_extension where extname = 'vector';"` to confirm pgvector.
- RabbitMQ: `docker compose exec <rabbitmq-service> rabbitmq-diagnostics -q check_running` and `rabbitmq-diagnostics -q check_port_connectivity`. For queue depth and DLQs, use the `claims-rabbitmq-ops` skill.
- AI gateway: hit its health endpoint from inside the network (`docker compose exec <gateway-service> wget -qO- localhost:<port>/health`). A 401/403 from Foundry usually means the gateway's Entra credential or role assignment is missing, not a container problem.

## MCP

The `docker` server in `.cursor/mcp.json` runs Docker's MCP Gateway with the `claims-workbench` profile. It exposes the Docker CLI as a tool and mounts the Docker socket, which is root-equivalent on the host. Prefer read commands (`ps`, `logs`, `inspect`, `compose config`) through MCP; run lifecycle changes in the terminal where the user can see them.
