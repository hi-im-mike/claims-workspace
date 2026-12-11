"""Widget runtime, publish-time inlining and the dedicated widget origin (no database needed)."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from claims_core import card_lint, cards, widget_build

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "product-lines/_shared/widgets/runtime/card-runtime.js"
TOKENS = ROOT / "product-lines/_shared/widgets/runtime/card-tokens.css"


def test_templates_carry_the_current_runtime():
    assert widget_build.build(check=True) == [], "run `python -m claims_core.widget_build` after editing the runtime"


def test_every_template_passes_the_widget_lint():
    for path in widget_build.templates():
        assert card_lint.lint_widget_template(path, set(cards.ACTIONS)) == [], path


def test_runtime_is_network_free_and_never_polls():
    js = RUNTIME.read_text()
    assert not re.search(r"setInterval|visibilitychange", js), "Teams widgets call tools only on user action"
    assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon)\s*\(", js)
    assert not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", js)
    assert "event.source !== window.parent" in js, "the runtime only listens to its host"


def test_tokens_define_both_themes_with_the_same_names():
    css = TOKENS.read_text()
    light = css.split('[data-theme="dark"]')[0]
    dark = css.split('[data-theme="dark"]')[1].split("}")[0]
    names = lambda block: set(re.findall(r"(--color[\w]+):", block))  # noqa: E731
    assert names(light) == names(dark)
    assert len(set(re.findall(r"--fontSizeBase\d+", css))) == 3, "three text sizes only (plan 6.8)"


def test_inline_replaces_only_marked_regions():
    html = "<style>\n/* @inline card-tokens.css */\nold\n/* @end card-tokens.css */\n.x{}\n</style>"
    out = widget_build.inline(html, {"card-tokens.css": ":root{}"})
    assert out == "<style>\n/* @inline card-tokens.css */\n:root{}\n/* @end card-tokens.css */\n.x{}\n</style>"


def test_widget_origin_serves_templates_with_their_csp(monkeypatch):
    monkeypatch.setenv("WIDGET_FRAME_ANCESTORS", "http://localhost:8080")
    from claims_core.config import get_settings
    get_settings.cache_clear()
    from workbench_api import widget_origin

    client = TestClient(widget_origin.app)
    resolved = cards.resolve("workers_comp", "first_payment", {"state": "FL"})
    ok = client.get(f"/cards/workers_comp/first_payment/widget.html?state=FL&v={resolved.widget_sha}")
    assert ok.status_code == 200 and ok.headers["content-type"].startswith("text/html")
    csp = ok.headers["content-security-policy"]
    assert csp.startswith("default-src 'none'") and "connect-src 'none'" in csp
    assert csp.endswith("frame-ancestors http://localhost:8080")
    assert ok.headers["x-content-type-options"] == "nosniff" and ok.headers["referrer-policy"] == "no-referrer"
    assert "set-cookie" not in ok.headers
    assert client.get("/cards/workers_comp/first_payment/widget.html?v=stale").status_code == 409
    assert client.get("/cards/workers_comp/nope/widget.html").status_code == 404
