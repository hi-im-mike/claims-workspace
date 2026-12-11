# ADR-0015 — Run separate MCP servers behind one gateway, packaged as one image for the pilot

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner (orchestration design, section 12, deferred decision 3)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only. Today one MCP server is mounted at `/mcp` in the API (`services/workbench_api/mcp_server.py`), with tools grouped by future server in `claims_core/tools.py`.

## Decision
*Recommended:* logically separate servers (`legacy-read`, `claim-search`, `rules`, `ocr`, `intake-read`, `cards`, and `rules-authoring` for authoring only) behind one gateway that enforces run tokens, shipped as one image for the pilot.

## Question
How are agent tools split into MCP servers?

## Options

### A — Separate servers behind one gateway, one image for the pilot **← recommended**
**Trade-off:** Some packaging work now; clean scopes later.
### B — One server with everything
**Rejected because (provisionally):** the rules-authoring scope must be impossible for runtime agents to reach; one server makes that a filter rather than a boundary.
### C — In-process tools for the pilot
**Rejected because (provisionally):** loses the MCP surface Teams and other hosts will need for `cards`.

## Consequences
**If accepted:** The rules-authoring milestone mounts its scope as a separate server; only the `/mcp` mount list changes in the API.
**Revisit if:** Gateway latency matters on the live path.
