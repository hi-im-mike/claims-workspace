"""MCP endpoint against the running stack (skipped outside it)."""
import asyncio
import json
import os

import httpx
import pytest

API = os.environ.get("API_BASE_URL", "http://api:8000")


def _api_up() -> bool:
    try:
        return httpx.get(f"{API}/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="api not reachable")


def _token(claim_id: str, tools: list[str]) -> str:
    return httpx.post(f"{API}/api/admin/run-token", json={"claim_id": claim_id, "tools": tools}, timeout=10).json()["token"]


async def _session_call(token: str, name: str, args: dict):
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    async with sse_client(f"{API}/mcp/sse", headers={"Authorization": f"Bearer {token}"}) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            result = await session.call_tool(name, args)
            return [t.name for t in listed.tools], result


def test_mcp_lists_read_only_tools_and_serves_bound_claim():
    names, result = asyncio.run(_session_call(_token("FL-10428", ["get_claim"]), "get_claim", {}))
    assert set(names) == {"get_claim", "list_documents", "search_claim_evidence", "get_obligations"}
    assert not result.isError
    assert json.loads(result.content[0].text)["claim_id"] == "FL-10428"


def test_mcp_refuses_tool_outside_token_allowlist():
    _, result = asyncio.run(_session_call(_token("FL-10428", ["get_claim"]), "get_obligations", {}))
    assert result.isError and "not allowed" in result.content[0].text


def test_mcp_rejects_missing_token():
    response = httpx.get(f"{API}/mcp/sse", timeout=5)
    assert response.status_code == 401
