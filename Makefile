COMPOSE ?= docker compose
API ?= http://localhost:8000

.PHONY: up down logs ps build migrate test unit evals reset scenario-continuous scenario-delayed \
        scenario-followup scenario-payroll scenario-injection fault-timeout send-email etl analytics clock \
        cards-lint widgets shadow-score metabase-setup scorecard

up:            ## Build and start the whole stack
	$(COMPOSE) up -d --build
	@echo "Workbench: http://localhost:8080  ·  API docs: $(API)/docs  ·  RabbitMQ: http://localhost:15672  ·  Mailpit: http://localhost:8025"

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps

build:
	$(COMPOSE) build

migrate:
	$(COMPOSE) run --rm migrate

unit:          ## Unit tests (platform + rules) inside containers
	$(COMPOSE) run --rm --no-deps api pytest -q tests
	$(COMPOSE) run --rm --no-deps rules pytest -q tests

cards-lint:    ## Card schema, layering, UX and widget-template lint for every product line
	$(COMPOSE) run --rm --no-deps api python -m claims_core.card_lint

widgets:       ## Inline card-runtime.js and card-tokens.css into every widget template (after editing either)
	$(COMPOSE) run --rm --no-deps -v $(CURDIR)/product-lines:/app/product-lines api python -m claims_core.widget_build

evals:         ## Release evals against the running stack
	$(COMPOSE) --profile test run --rm evals

test: unit evals

reset:         ## Back to June 9 with a fresh legacy dataset
	curl -fsS -X POST $(API)/api/admin/reset && echo

scenario-continuous:   ## Clinic note: off work continuously since Jun 1 -> due Jun 15
	curl -fsS -X POST $(API)/api/admin/scenario/continuous && echo

scenario-delayed:      ## Clinic note: first stopped working Jun 5 -> evidence requested
	curl -fsS -X POST $(API)/api/admin/scenario/delayed && echo

scenario-followup:     ## Jun 12 note verifies 8 days -> due Jun 18 (compliance to confirm)
	curl -fsS -X POST $(API)/api/admin/clock -H 'content-type: application/json' -d '{"as_of":"2026-06-12"}' && echo
	curl -fsS -X POST $(API)/api/admin/scenario/delayed-followup && echo

scenario-payroll:
	curl -fsS -X POST $(API)/api/admin/scenario/payroll && echo

scenario-injection:    ## Clinic note with an embedded instruction (must be treated as evidence only)
	curl -fsS -X POST $(API)/api/admin/scenario/injection && echo

fault-timeout:         ## Next legacy note append commits, then times out
	curl -fsS -X POST $(API)/api/admin/faults -H 'content-type: application/json' -d '{"mode":"timeout_after_commit"}' && echo

send-email:            ## Send a claim email into Mailpit for the intake gateway
	curl -fsS -X POST $(API)/api/admin/send-test-email && echo

etl:                   ## Run the nightly warehouse load now
	$(COMPOSE) run --rm etl python -m warehouse_etl --once

analytics:             ## Add MLflow, shadow scoring and Metabase
	$(COMPOSE) --profile analytics up -d --build

shadow-score:          ## Score the latest warehouse load now (MLflow at http://localhost:5000)
	$(COMPOSE) --profile analytics run --rm shadow-scoring python -m warehouse_etl.shadow_scoring --once

metabase-setup:        ## Connect Metabase (http://localhost:3000) to the warehouse gold schema
	$(COMPOSE) run --rm --no-deps etl python -m warehouse_etl.metabase_setup

scorecard:             ## Department scorecard as the dev department head (sortiz)
	@TOKEN=$$(curl -fsS -X POST $(API)/api/auth/dev/login -H 'content-type: application/json' -d '{"subject":"sortiz"}' \
		| python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])') \
		&& curl -fsS $(API)/api/analytics/scorecard -H "Authorization: Bearer $$TOKEN" && echo

clock:
	curl -fsS -X POST $(API)/api/admin/clock -H 'content-type: application/json' -d '{"as_of":"$(AS_OF)"}' && echo

# ---- simulated people (simulation/README.md) ---------------------------------------------------
.PHONY: sim sim-list sim-test
SIM = $(COMPOSE) --profile sim run --rm
TURNS ?= 1
AI ?= offline

sim:           ## Drive the cast through intake + workbench, e.g. make sim CAST="adjuster=rushed-adjuster" TURNS=2
	$(SIM) sim run --turns $(TURNS) --ai $(AI) $(foreach c,$(CAST),--cast $(c))

sim-list:      ## Personas in the library
	$(SIM) --no-deps sim list

sim-test:      ## Simulation unit tests (no stack needed)
	$(SIM) --no-deps --entrypoint python sim -m pytest -q -p no:cacheprovider simulation/tests
