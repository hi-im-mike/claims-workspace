"""Department scorecard from the warehouse gold layer. Aggregates only: no claim rows, no shadow scores.

The warehouse runs a day behind by design, so every response says which day it covers.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import text

from claims_core.authz import Role, require_role
from claims_core.config import get_settings
from claims_core.ports import Principal
from warehouse_etl.pipeline import engine as warehouse_engine

try:
    from ..deps import current_principal
except ImportError:
    # Until the identity milestone lands `workbench_api.deps`, accept dev persona headers in dev mode only.
    def current_principal(x_dev_role: str | None = Header(None), x_dev_team: str | None = Header(None),
                          x_dev_user: str | None = Header(None)) -> Principal:
        if get_settings().identity_provider != "dev" or not x_dev_role:
            raise HTTPException(401, "authentication required")
        return Principal(subject=f"dev:{x_dev_user or x_dev_role}", name=x_dev_user or x_dev_role, role=x_dev_role,
                         client_ids=["*"], team=x_dev_team)

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

ALL_TEAMS = (Role.DEPARTMENT_HEAD, Role.COMPLIANCE, Role.PLATFORM)


def _scope(principal: Principal) -> str | None:
    """None means every team; otherwise the one team this principal may see."""
    require_role(principal, Role.SUPERVISOR, *ALL_TEAMS)
    if principal.role == Role.SUPERVISOR:
        if not principal.team:
            raise HTTPException(403, "supervisor has no team")
        return principal.team
    return None


def _rows(sql: str, **params) -> list[dict]:
    with warehouse_engine().connect() as conn:
        return [dict(r._mapping) for r in conn.execute(text(sql), params)]


@router.get("/scorecard")
def scorecard(period_end: date | None = None, principal: Principal = Depends(current_principal)) -> dict:
    team = _scope(principal)
    snap = _rows("""select period_end, run_id, due, on_time, on_time_rate, claims_open, published_at
                    from gold.scorecard_snapshots
                    where cast(:p as date) is null or period_end = :p
                    order by period_end desc limit 1""", p=period_end)
    if not snap:
        raise HTTPException(404, "no warehouse load yet")
    snapshot = snap[0]
    kpis = _rows("""select metric, dimension, dim_value, value from gold.kpi_daily
                    where period_end = :p and (cast(:team as text) is null or (dimension = 'team' and dim_value = :team))
                    order by metric, dimension, dim_value""", p=snapshot["period_end"], team=team)
    overall = {k["metric"]: float(k["value"]) for k in kpis if k["dimension"] == "all"}
    by_team: dict[str, dict[str, float]] = {}
    for k in kpis:
        if k["dimension"] == "team":
            by_team.setdefault(k["dim_value"], {})[k["metric"]] = float(k["value"])
    if team is not None:
        mine = by_team.get(team, {})
        snapshot = snapshot | {"due": int(mine.get("first_payments_due", 0)),
                               "on_time": int(mine.get("first_payments_on_time", 0)),
                               "on_time_rate": mine.get("first_payment_on_time_rate"),
                               "claims_open": int(mine.get("claims_open", 0))}
    return {
        "source_through": snapshot["period_end"],
        "freshness": f"warehouse covers activity through {snapshot['period_end']}; today's work is in the workbench",
        "scope": {"team": team} if team else {"team": "all"},
        "snapshot": snapshot,
        "kpis": overall if team is None else by_team.get(team, {}),
        "by_team": by_team,
    }


@router.get("/kpis/{metric}")
def kpi_history(metric: str, days: int = 30, principal: Principal = Depends(current_principal)) -> dict:
    team = _scope(principal)
    rows = _rows("""select period_end, dim_value, value from gold.kpi_daily
                    where metric = :m and dimension = :dim and (cast(:team as text) is null or dim_value = :team)
                    order by period_end desc limit :n""",
                 m=metric, dim="team" if team else "all", team=team, n=max(1, min(days, 365)))
    return {"metric": metric, "scope": team or "all",
            "series": [{"period_end": r["period_end"], "value": float(r["value"])} for r in reversed(rows)]}


@router.get("/refreshes")
def refreshes(limit: int = 10, principal: Principal = Depends(current_principal)) -> list[dict]:
    require_role(principal, *ALL_TEAMS)
    return _rows("""select run_id, source_through, status, rows_loaded, rejects, loaded_at, published_at
                    from etl.runs order by source_through desc limit :n""", n=max(1, min(limit, 100)))
