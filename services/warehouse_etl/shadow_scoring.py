"""Shadow risk scoring, tracked in MLflow. Evaluation only: scores never reach the adjuster queue.

After each published warehouse load, train a small model on gold claim facts, log params, metrics
and the model to MLflow (registered as SHADOW_MODEL_NAME), score every claim into
`ml.risk_score_shadow` and emit `risk_score.shadow.computed` with references only.

The target in the proposal is supervisor escalation within 30 days. There is no escalation history
yet, so the label is a documented proxy (in review, a blocked obligation, or a missed first payment)
until real escalation outcomes land in the warehouse.

    python -m warehouse_etl.shadow_scoring --once
    python -m warehouse_etl.shadow_scoring --loop
"""
from __future__ import annotations

import argparse
import logging
import time
from datetime import date
from typing import Any

from sqlalchemy import text

from claims_core import db as workbench_db
from claims_core import events as ev
from claims_core.config import get_settings
from claims_core.logging import configure, log
from claims_core.outbox import emit

from . import pipeline

logger = logging.getLogger("shadow-scoring")

FEATURES = ["age_days", "documents", "notes", "payments_paid", "paid_amount", "has_obligation", "days_to_due",
            "provisional"]
LABEL = "escalation_proxy"


def features(fact: dict[str, Any], through: date) -> list[float]:
    due = fact["first_payment_due"]
    return [
        float(fact["age_days"] or 0), float(fact["documents"]), float(fact["notes"]), float(fact["payments_paid"]),
        float(fact["paid_amount"] or 0), 1.0 if due else 0.0, float((due - through).days) if due else 30.0,
        1.0 if fact["provisional"] else 0.0,
    ]


def proxy_label(fact: dict[str, Any]) -> int:
    return int(fact["status"] == "in_review" or fact["blockers"] > 0 or fact["on_time"] is False)


def band(score: float) -> str:
    return "high" if score >= 0.66 else "medium" if score >= 0.33 else "low"


def next_run() -> dict[str, Any] | None:
    with pipeline.engine().connect() as conn:
        row = conn.execute(text("""
            select r.run_id, r.source_through from etl.runs r
            where r.status = 'published'
              and not exists (select 1 from ml.risk_score_shadow s where s.run_id = r.run_id)
            order by r.source_through desc limit 1""")).first()
    return dict(row._mapping) if row else None


def score(run_id: str, through: date) -> dict[str, Any]:
    import mlflow
    import numpy as np
    from mlflow.models import infer_signature
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    with pipeline.engine().connect() as conn:
        facts = [dict(r._mapping) for r in conn.execute(text(
            "select * from gold.claim_facts where source_through = :t order by claim_id"), {"t": through})]
    if not facts:
        raise RuntimeError(f"no gold claim facts for {through}")
    X = np.array([features(f, through) for f in facts])
    y = np.array([proxy_label(f) for f in facts])

    s = get_settings()
    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment(s.shadow_model_name)
    with mlflow.start_run(run_name=run_id) as active:
        mlflow.set_tags({"mode": "shadow", "source_through": through.isoformat(), "etl_run_id": run_id,
                         "label": f"{LABEL} (stand-in for supervisor escalation within 30 days)"})
        mlflow.log_params({"features": ",".join(FEATURES), "model": "logistic_regression", "class_weight": "balanced",
                           "rows": len(facts)})
        if len(set(y.tolist())) > 1:
            model = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000))
            model.fit(X, y)
            scores = model.predict_proba(X)[:, 1]
            mlflow.log_metric("train_accuracy", float(model.score(X, y)))
            info = mlflow.sklearn.log_model(model, "model", signature=infer_signature(X, scores),
                                            registered_model_name=s.shadow_model_name)
            model_version = f"{s.shadow_model_name}/{info.registered_model_version}"
        else:
            scores = np.full(len(facts), float(y.mean()))
            mlflow.set_tag("fallback", "single-class label; constant prior score")
            model_version = f"{s.shadow_model_name}/prior"
        mlflow.log_metrics({"positives": int(y.sum()), "positive_rate": float(y.mean()),
                            "mean_score": float(scores.mean())})
        mlflow_run_id = active.info.run_id

    rows = [{"run_id": run_id, "claim_id": f["claim_id"], "source_through": through, "model_version": model_version,
             "score": round(float(sc), 4), "score_band": band(float(sc))} for f, sc in zip(facts, scores)]
    with pipeline.engine().begin() as conn:
        conn.execute(text("delete from ml.risk_score_shadow where run_id = :r"), {"r": run_id})
        conn.execute(text("""
            insert into ml.risk_score_shadow (run_id, claim_id, source_through, model_version, score, score_band)
            values (:run_id, :claim_id, :source_through, :model_version, :score, :score_band)"""), rows)

    event = ev.EventEnvelope(event_id=f"evt-shadow-score-{through.isoformat()}", event_type=ev.RISK_SCORE_SHADOW_COMPUTED,
                             subject_ref=f"model/{s.shadow_model_name}", correlation_id=run_id,
                             payload={"run_id": run_id, "model_version": model_version,
                                      "source_through": through.isoformat(), "rows_loaded": len(rows)})
    with workbench_db.tx() as conn:
        emit(conn, event)
    bands = {b: sum(1 for r in rows if r["score_band"] == b) for b in ("low", "medium", "high")}
    log(logger, "shadow scores computed", run_id=run_id, model_version=model_version, mlflow_run_id=mlflow_run_id,
        claims=len(rows), **bands)
    return {"run_id": run_id, "model_version": model_version, "mlflow_run_id": mlflow_run_id, "claims": len(rows),
            "bands": bands}


def main() -> None:
    parser = argparse.ArgumentParser(prog="warehouse_etl.shadow_scoring")
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    configure("shadow-scoring")
    pipeline.ensure_schema()
    while True:
        try:
            pending = next_run()
            if pending:
                print(score(pending["run_id"], pending["source_through"]), flush=True)
            elif args.once:
                print("no published warehouse load waiting for scores", flush=True)
        except Exception as exc:
            log(logger, "shadow scoring failed", error=type(exc).__name__, detail=str(exc)[:300])
            if not args.loop:
                raise
        if not args.loop:
            return
        time.sleep(get_settings().shadow_poll_seconds)


if __name__ == "__main__":
    main()
