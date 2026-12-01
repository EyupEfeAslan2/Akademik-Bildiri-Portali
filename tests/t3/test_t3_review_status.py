"""BR-21: a late review is accepted, but flagged (view core.v_t3_review_status)."""
import pytest

DEADLINE = ("INSERT INTO core.track_deadline (track_id, deadline_type, valid_from, due_at, changed_by) "
            "VALUES (%s, 'REVIEW', now() + %s::interval, now() + %s::interval, %s)")


def set_deadline(conn, review, due, changed="0 seconds"):
    """A REVIEW deadline `due` from now (e.g. '-1 hour'); `changed` makes a later version."""
    conn.execute(DEADLINE, (review["track"], changed, due, review["chair"]))


def status(conn, review):
    return conn.execute("SELECT review_status FROM core.v_t3_review_status "
                        "WHERE assignment_id = %s", (review["assignment"],)).fetchone()[0]


def remove_review(conn, review):
    conn.execute("DELETE FROM core.review WHERE assignment_id = %s", (review["assignment"],))


def test_review_before_deadline_is_on_time(conn, review):
    """BR-21: review before the deadline is ON_TIME"""
    set_deadline(conn, review, "1 day")
    assert status(conn, review) == "ON_TIME"


def test_late_review_is_accepted_and_flagged(conn, review):
    """BR-21: review after the deadline is saved and flagged LATE"""
    set_deadline(conn, review, "-1 hour")
    remove_review(conn, review)
    conn.execute("INSERT INTO core.review (assignment_id, version_no, recommendation, confidence) "
                 "VALUES (%s, 1, 2, 5)", (review["assignment"],))       # not refused
    assert status(conn, review) == "LATE"


@pytest.mark.parametrize("due, expected", [("1 day", "PENDING"), ("-1 hour", "OVERDUE")])
def test_missing_review(conn, review, due, expected):
    """BR-21: no review yet is PENDING before the deadline, OVERDUE after it"""
    set_deadline(conn, review, due)
    remove_review(conn, review)
    assert status(conn, review) == expected


def test_extended_deadline_counts(conn, review):
    """BR-21: after an extension, the latest deadline counts (LATE becomes ON_TIME)"""
    set_deadline(conn, review, "-1 hour")
    assert status(conn, review) == "LATE"
    set_deadline(conn, review, "1 day", changed="1 second")
    assert status(conn, review) == "ON_TIME"


def test_cancelled_assignment_not_listed(conn, review):
    """BR-21: a cancelled assignment does not appear"""
    conn.execute("UPDATE core.review_assignment SET status = 'CANCELLED' WHERE assignment_id = %s",
                 (review["assignment"],))
    n = conn.execute("SELECT count(*) FROM core.v_t3_review_status WHERE assignment_id = %s",
                     (review["assignment"],)).fetchone()[0]
    assert n == 0