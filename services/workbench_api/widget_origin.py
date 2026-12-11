"""Dedicated widget origin (plan 6.4): serves card widget templates, never the API.

Run as its own process on its own port (compose service `widgets`), so widgets never share an origin with
the API or the workbench page. The card host loads them into `<iframe sandbox="allow-scripts">` (opaque
origin, no cookies or storage), and each response carries the card's CSP built from its resolved
`security_policy`, plus `frame-ancestors` for the pages allowed to embed it.

    GET /cards/{product_line}/{workflow}/widget.html?state=FL&county=…&v=<widget_sha>

`v` pins the template: if the resolved card's widget_sha differs (a deploy changed the template under an
open page), the request fails with 409 and the host shows "Reload card". Templates hold no claim data, so
no authentication is needed here; data only ever arrives through the host bridge.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse, Response

from claims_core import cards
from claims_core.config import get_settings
from claims_core.logging import configure

configure("widgets")
app = FastAPI(title="Claims Workbench widget origin", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)


def headers_for(resolved: cards.ResolvedCard) -> dict[str, str]:
    ancestors = " ".join(get_settings().widget_frame_ancestors.split(",")).strip() or "'none'"
    return {
        "Content-Security-Policy": f"{resolved.csp()}; frame-ancestors {ancestors}",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "cross-origin",
        "Cache-Control": "public, max-age=300",
        "ETag": f'"{resolved.widget_sha}"',
    }


@app.get("/healthz", response_class=PlainTextResponse)
def healthz() -> str:
    return "ok"


@app.get("/cards/{product_line}/{workflow}/widget.html")
def widget(product_line: str, workflow: str, v: str | None = None, state: str | None = None,
           county: str | None = None, city: str | None = None) -> Response:
    jurisdiction = {k: val for k, val in (("state", state), ("county", county), ("city", city)) if val}
    try:
        resolved = cards.resolve(product_line, workflow, jurisdiction)
    except KeyError as exc:
        raise HTTPException(404, "no such card") from exc
    if v is not None and v != resolved.widget_sha:
        raise HTTPException(409, "widget template changed; reload the card")
    return Response(cards.widget_html(resolved), media_type="text/html; charset=utf-8", headers=headers_for(resolved))
