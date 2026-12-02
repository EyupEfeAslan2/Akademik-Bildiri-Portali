"""BR-25: core.audit_log is append-only."""
import pytest


@pytest.fixture
def entry(w):
    return w.one("INSERT INTO core.audit_log (action, entity_type, entity_id, new_value) "
                 "VALUES ('TEST', 'Submission', 1, '{\"a\": 1}') RETURNING log_id")


def test_rows_can_be_added(w, entry):
    assert entry > 0


@pytest.mark.parametrize("sql", [
    "UPDATE core.audit_log SET action = 'CHANGED'",
    "DELETE FROM core.audit_log",
    "TRUNCATE core.audit_log",
])
def test_change_is_refused(w, entry, sql):
    with w.refused("br25_audit_append_only"):
        w.conn.execute(sql)
    # the row is still there, unchanged
    assert w.count("SELECT count(*) FROM core.audit_log WHERE action = 'TEST'") == 1
