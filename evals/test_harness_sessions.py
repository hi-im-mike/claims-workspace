"""The harness itself: a fresh runner must still log in before its first persona call."""
from evals.harness import stack as stack_module
from evals.harness.stack import Stack


def test_first_session_logs_in_even_right_after_boot(monkeypatch):
    calls: list[dict] = []
    s = Stack()
    monkeypatch.setattr(s, "_post", lambda path, json=None: calls.append(json) or {"token": "tok-1"})
    monkeypatch.setattr(stack_module.time, "monotonic", lambda: 5.0)  # a CI runner booted five seconds ago

    assert s.headers("qharper") == {"Authorization": "Bearer tok-1"}
    assert calls == [{"subject": "qharper"}]

    s.headers("qharper")
    assert len(calls) == 1, "a fresh session is reused, not re-issued"

    monkeypatch.setattr(stack_module.time, "monotonic", lambda: 5.0 + stack_module.SESSION_REFRESH_SECONDS + 1)
    s.headers("qharper")
    assert len(calls) == 2, "an old session is refreshed"
