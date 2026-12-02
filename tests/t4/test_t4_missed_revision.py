import pytest


def prepare(w, reviews=3, justification=None):
    w.conference(k=3)
    sid = w.paper()
    w.start_review(w.chair, sid)
    w.reviews(sid, reviews)

    assert w.decide(
        w.chair, sid,
        "REVISION_REQUESTED",
        justification
    ) == 1

    return sid


def deadline(w, days):
    w.conn.execute(
        """
        INSERT INTO core.track_deadline (
            track_id, deadline_type,
            due_at, changed_by
        )
        VALUES (
            %s, 'REVISION',
            NOW() + make_interval(days => %s),
            %s
        )
        """,
        (w.track, days, w.chair)
    )


@pytest.mark.parametrize(
    "decision", ["ACCEPTED", "REJECTED"]
)
def test_missed_revision_final_decision(w, decision):
    sid = prepare(w)
    deadline(w, -1)

    assert w.decide(w.chair, sid, decision) == 2
    assert w.status_of(sid) == decision

    assert w.run(
        """
        SELECT round, type
        FROM core.decision
        WHERE submission_id = %s
        ORDER BY round
        """,
        sid
    ) == [
        (1, "REVISION_REQUESTED"),
        (2, decision)
    ]

    assert w.run(
        """
        SELECT
            new_value->>'review_round_used',
            new_value->>'revision_deadline_missed'
        FROM core.audit_log
        WHERE entity_id = %s
          AND entity_type = 'Submission'
          AND action = 'DECISION_RECORDED'
        ORDER BY log_id DESC
        LIMIT 1
        """,
        sid
    ) == [("1", "true")]


@pytest.mark.parametrize("days", [0, 1])
def test_revision_deadline_not_expired(w, days):
    sid = prepare(w)
    deadline(w, days)

    with w.refused("br23_decision_status"):
        w.decide(w.chair, sid, "ACCEPTED")

    assert w.status_of(sid) == "REVISION_REQUESTED"


def test_missing_revision_deadline(w):
    sid = prepare(w)

    with w.refused("br23_decision_status"):
        w.decide(w.chair, sid, "ACCEPTED")


def test_missed_revision_cannot_request_again(w):
    sid = prepare(w)
    deadline(w, -1)

    with w.refused("br23_decision_status"):
        w.decide(w.chair, sid, "REVISION_REQUESTED")


def test_direct_transition_before_deadline_refused(w):
    sid = prepare(w)
    deadline(w, 1)

    with w.refused("br23_status_transition"):
        w.status(sid, "REJECTED")


def test_missed_revision_below_k_needs_reason(w):
    sid = prepare(
        w,
        reviews=2,
        justification="Only two reviews available"
    )

    deadline(w, -1)

    with w.refused("br22_reviews_below_k"):
        w.decide(w.chair, sid, "REJECTED")

    assert w.decide(
        w.chair, sid,
        "REJECTED",
        "Revision not delivered; two reviews available"
    ) == 2

    assert w.status_of(sid) == "REJECTED"
