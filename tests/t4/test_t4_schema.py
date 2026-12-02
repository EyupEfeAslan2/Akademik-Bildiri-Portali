"""The four T4 tables exist with their columns (exact keys and foreign keys are
checked by tests/test_schema.py; this file makes sure the T4 part is present)."""
import pytest

T4_COLUMNS = {
    "status_transition": {"from_status", "to_status"},
    "decision": {"submission_id", "round", "type", "decided_by", "justification", "decided_at"},
    "notification": {"notification_id", "person_id", "type", "entity_type", "entity_id",
                     "created_at"},
    "audit_log": {"log_id", "actor_id", "action", "entity_type", "entity_id", "old_value",
                  "new_value", "created_at"},
}


@pytest.mark.parametrize("table", sorted(T4_COLUMNS))
def test_t4_table_has_its_columns(conn, table):
    found = {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'core' AND table_name = %s", (table,))}
    assert T4_COLUMNS[table] <= found, f"core.{table} is missing {T4_COLUMNS[table] - found}"


def test_decision_is_one_per_submission_and_round(conn):
    pk = conn.execute(
        "SELECT array_agg(a.attname ORDER BY a.attname) FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = 'core.decision'::regclass AND i.indisprimary").fetchone()[0]
    assert pk == ["round", "submission_id"]
