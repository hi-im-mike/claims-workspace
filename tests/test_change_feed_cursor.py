"""The change-feed cursor never overwrites a cursor that moved while legacy was being read (a demo reset)."""
import uuid

import pytest
from sqlalchemy import text

from claims_core.models import Change
from workers import change_feed


class FakeLegacy:
    def __init__(self, changes, next_cursor, during=None):
        self.changes, self.next_cursor, self.during = changes, next_cursor, during

    def changes_since(self, cursor):
        if self.during:
            self.during()
        return self.changes, self.next_cursor


@pytest.fixture()
def feed(db, monkeypatch):
    source = f"test-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(change_feed, "SOURCE", source)

    def run(sql, **params):
        with db.begin() as conn:
            return conn.execute(text(sql), {"s": source, **params})

    def cursor():
        row = run("select cursor from change_feed_cursor where source = :s").first()
        return row[0] if row else None

    def use(legacy):
        monkeypatch.setattr(change_feed.factory, "legacy", lambda: legacy)

    yield run, cursor, use
    run("delete from change_feed_cursor where source = :s")


def _doc_change(cursor):
    return Change(cursor=cursor, kind="document.added", claim_id="FL-TEST", claim_version=1,
                  document_id=f"DOC-{uuid.uuid4().hex[:8]}")


def _emitted(db, document_id):
    with db.connect() as conn:
        return conn.execute(text("select count(*) from outbox where envelope->'payload'->>'document_id' = :d"),
                            {"d": document_id}).scalar()


def test_cursor_advances_normally(db, feed):
    run, cursor, use = feed
    change = _doc_change("5")
    use(FakeLegacy([change], "5"))
    assert change_feed.poll_once() == 1
    assert cursor() == "5" and _emitted(db, change.document_id) == 1


def test_reset_during_read_is_not_overwritten(db, feed):
    run, cursor, use = feed
    run("insert into change_feed_cursor (source, cursor) values (:s, '14')")
    use(FakeLegacy([], "14", during=lambda: run("delete from change_feed_cursor where source = :s")))
    with pytest.raises(change_feed.CursorMoved):
        change_feed.poll_once()
    assert cursor() is None


def test_batch_read_against_a_moved_cursor_is_dropped(db, feed):
    run, cursor, use = feed
    run("insert into change_feed_cursor (source, cursor) values (:s, '14')")
    change = _doc_change("15")
    use(FakeLegacy([change], "15", during=lambda: run("update change_feed_cursor set cursor = '3' where source = :s")))
    with pytest.raises(change_feed.CursorMoved):
        change_feed.poll_once()
    assert cursor() == "3" and _emitted(db, change.document_id) == 0
