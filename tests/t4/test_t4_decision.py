"""BR-22 (chair decides after K reviews), BR-24 (no conflict), BR-26 (revision
limit in round 2) and the atomic decision: decision, status, notifications and
audit records are written together, or not at all."""
import pytest


def under_review(w, reviews=3, authors=None, **policy):
    """A paper under review with `reviews` completed reviews in round 1."""
    w.conference(**policy)
    sid = w.paper(authors)
    w.status(sid, "UNDER_REVIEW")
    w.reviews(sid, reviews)
    return sid


def audit(w, sid, action=None):
    return w.count("SELECT count(*) FROM core.audit_log WHERE entity_id = %s "
                   "AND entity_type = 'Submission' AND (%s::text IS NULL OR action = %s)",
                   sid, action, action)


def decisions(w, sid):
    return w.count("SELECT count(*) FROM core.decision WHERE submission_id = %s", sid)


# ---- happy path and atomicity ------------------------------------------------
def test_accept_with_k_reviews_writes_everything_together(w):
    first, second = w.person("First author"), w.person("Second author")
    sid = under_review(w, reviews=3, authors=[first, second], k=3)

    assert w.decide(w.chair, sid, "ACCEPTED") == 1

    assert w.run("SELECT round, type, decided_by, justification FROM core.decision "
                 "WHERE submission_id = %s", sid) == [(1, "ACCEPTED", w.chair, None)]
    assert w.status_of(sid) == "ACCEPTED"
    notified = w.run("SELECT person_id, type FROM core.notification "
                     "WHERE entity_type = 'Submission' AND entity_id = %s", sid)
    assert sorted(notified) == sorted([(first, "DECISION"), (second, "DECISION")])
    recorded = w.run("SELECT old_value->>'status', new_value->>'status' FROM core.audit_log "
                     "WHERE entity_id = %s AND action = 'DECISION_RECORDED'", sid)
    assert recorded == [("UNDER_REVIEW", "ACCEPTED")]
    assert audit(w, sid, "DECISION_BELOW_K_REVIEWS") == 0


def test_refused_decision_writes_nothing(w):
    sid = under_review(w, reviews=1, k=3)
    with w.refused("br22_reviews_below_k"):
        w.decide(w.chair, sid, "ACCEPTED")
    assert w.status_of(sid) == "UNDER_REVIEW"
    assert decisions(w, sid) == 0
    assert w.count("SELECT count(*) FROM core.notification WHERE entity_id = %s", sid) == 0
    assert audit(w, sid) == 0


# ---- BR-22: K reviews or a justification ----------------------------------------
def test_fewer_than_k_reviews_need_a_justification(w):
    sid = under_review(w, reviews=2, k=3)
    with w.refused("br22_reviews_below_k"):
        w.decide(w.chair, sid, "REJECTED")
    with w.refused("br22_reviews_below_k"):
        w.decide(w.chair, sid, "REJECTED", "   ")  # blank is not a justification


def test_fewer_than_k_reviews_accepted_with_justification_and_recorded(w):
    sid = under_review(w, reviews=2, k=3)
    assert w.decide(w.chair, sid, "REJECTED", "Only two reviewers answered in time") == 1
    assert w.status_of(sid) == "REJECTED"
    assert w.count("SELECT count(*) FROM core.decision WHERE submission_id = %s "
                   "AND justification = 'Only two reviewers answered in time'", sid) == 1
    exception = w.run("SELECT new_value->>'completed_reviews', new_value->>'k' "
                      "FROM core.audit_log WHERE entity_id = %s "
                      "AND action = 'DECISION_BELOW_K_REVIEWS'", sid)
    assert exception == [("2", "3")]


def test_reviews_of_other_rounds_do_not_count(w):
    sid = under_review(w, reviews=2, k=2)
    w.decide(w.chair, sid, "REVISION_REQUESTED")  # round 1 used its 2 reviews
    w.status(sid, "REVISED")
    w.start_review(w.chair, sid)                  # round 2 starts: no review done yet
    with w.refused("br22_reviews_below_k"):
        w.decide(w.chair, sid, "ACCEPTED")        # round 1 reviews do not count in round 2


def test_early_round_two_assignment_does_not_change_the_round(w):
    # an extra reviewer numbered "round 2" by mistake must not move the decision to round 2
    sid = under_review(w, reviews=3, k=3)
    stray = w.person("Stray reviewer")
    w.conn.execute(
        """
        INSERT INTO core.conference_member (
            conference_id, person_id, role,
            invitation_status, responded_at
        )
        VALUES (%s, %s, 'REVIEWER', 'ACCEPTED', NOW())
        """,
        (w.conf, stray)
    )
    w.conn.execute("INSERT INTO core.review_assignment (submission_id, reviewer_id, round, "
                   "assigned_by) VALUES (%s, %s, 2, %s)", (sid, stray, w.chair))
    assert w.decide(w.chair, sid, "ACCEPTED") == 1


# ---- BR-22: who may decide ----------------------------------------------------------
def test_non_chair_is_refused(w):
    sid = under_review(w, reviews=3)
    with w.refused("br22_chair_only"):
        w.decide(w.person("Stranger"), sid, "ACCEPTED")
    assert w.status_of(sid) == "UNDER_REVIEW"


def test_invited_but_not_accepted_chair_is_refused(w):
    sid = under_review(w, reviews=3)
    invited = w.person("Invited chair")
    w.conn.execute("INSERT INTO core.conference_member (conference_id, person_id, role, "
                   "invitation_status) VALUES (%s, %s, 'CHAIR', 'INVITED')", (w.conf, invited))
    with w.refused("br22_chair_only"):
        w.decide(invited, sid, "ACCEPTED")


def test_reviewer_is_not_a_chair(w):
    sid = under_review(w, reviews=3)
    reviewer = w.person("Reviewer of this conference")
    w.conn.execute("INSERT INTO core.conference_member (conference_id, person_id, role, "
                   "invitation_status) VALUES (%s, %s, 'REVIEWER', 'ACCEPTED')",
                   (w.conf, reviewer))
    with w.refused("br22_chair_only"):
        w.decide(reviewer, sid, "ACCEPTED")


# ---- BR-24: conflict of interest ------------------------------------------------------
def test_chair_who_is_an_author_is_refused(w):
    # the chair must be an author from the start: the authorship lock (BR-08) refuses
    # later changes to the author list once the paper is under review
    w.conference()
    sid = w.paper([w.person("Author"), w.chair])
    w.status(sid, "UNDER_REVIEW")
    w.reviews(sid, 3)
    with w.refused("br24_conflict_of_interest"):
        w.decide(w.chair, sid, "ACCEPTED")


def test_declared_conflict_is_refused_in_either_direction(w):
    sid = under_review(w, reviews=3)
    w.conn.execute("INSERT INTO core.declared_conflict (person_a, person_b, reason) "
                   "VALUES (%s, %s, 'former supervisor')", (w.authors[0], w.chair))
    with w.refused("br24_conflict_of_interest"):
        w.decide(w.chair, sid, "ACCEPTED")


@pytest.mark.parametrize(
    "years_ago, conflict",
    [(0, True), (3, True), (4, False), (-1, False)]
)
def test_co_authorship_within_n_years_is_a_conflict(w, years_ago, conflict):
    # Shared T2/T4 rule uses the current calendar year.
    pub_year = w.one(
        "SELECT EXTRACT(YEAR FROM CURRENT_DATE)::integer"
    ) - years_ago
    sid = under_review(w, reviews=3, k=3, n=3)
    pub = w.one("INSERT INTO core.publication (title, year) VALUES ('Old paper', %s) "
                "RETURNING publication_id", pub_year)
    for person in (w.chair, w.authors[0]):
        w.conn.execute("INSERT INTO core.publication_author VALUES (%s, %s)", (pub, person))
    assert w.one("SELECT core.fn_t4_has_conflict(%s, %s)", w.chair, sid) is conflict
    if conflict:
        with w.refused("br24_conflict_of_interest"):
            w.decide(w.chair, sid, "ACCEPTED")
    else:
        assert w.decide(w.chair, sid, "ACCEPTED") == 1


# ---- one decision per round, the status must allow it --------------------------------
def test_second_decision_in_the_same_round_is_refused(w):
    sid = under_review(w, reviews=3)
    w.decide(w.chair, sid, "ACCEPTED")
    with w.refused("br22_one_decision_per_round"):
        w.decide(w.chair, sid, "REJECTED")
    assert decisions(w, sid) == 1
    assert w.status_of(sid) == "ACCEPTED"


def test_no_decision_while_waiting_for_the_revision(w):
    # after REVISION_REQUESTED the next round has not started: the paper is not UNDER_REVIEW
    sid = under_review(w, reviews=3)
    w.decide(w.chair, sid, "REVISION_REQUESTED")
    with w.refused("br23_decision_status"):
        w.decide(w.chair, sid, "ACCEPTED")
    assert decisions(w, sid) == 1


def test_only_papers_under_review_can_be_decided(w):
    w.conference()
    sid = w.paper()                              # still SUBMITTED
    w.reviews(sid, 3)
    with w.refused("br23_decision_status"):
        w.decide(w.chair, sid, "ACCEPTED")


def test_unknown_submission_is_refused(w):
    w.conference()
    with w.refused("br22_submission_exists"):
        w.decide(w.chair, 999999999, "ACCEPTED")


def test_unknown_decision_type_is_refused(w):
    sid = under_review(w, reviews=3)
    with w.refused("br22_decision_type"):
        w.decide(w.chair, sid, "MAYBE")


# ---- BR-26: second round -----------------------------------------------------------------
def test_round_two_can_accept_after_a_revision(w):
    sid = under_review(w, reviews=3, k=3)
    assert w.decide(w.chair, sid, "REVISION_REQUESTED") == 1
    w.status(sid, "REVISED")
    w.start_review(w.chair, sid)
    assert w.status_of(sid) == "UNDER_REVIEW"
    w.reviews(sid, 3, round_no=2)
    assert w.decide(w.chair, sid, "ACCEPTED") == 2
    assert w.status_of(sid) == "ACCEPTED"


def test_round_two_cannot_request_another_revision(w):
    sid = under_review(w, reviews=3, k=3, max_revisions=1)
    w.decide(w.chair, sid, "REVISION_REQUESTED")
    w.status(sid, "REVISED")
    w.start_review(w.chair, sid)
    w.reviews(sid, 3, round_no=2)
    with w.refused("br26_revision_limit"):
        w.decide(w.chair, sid, "REVISION_REQUESTED")
    assert decisions(w, sid) == 1


# ---- starting a review round ----------------------------------------------------------------
def test_chair_starts_review_and_it_is_audited(w):
    w.conference()
    sid = w.paper()
    w.start_review(w.chair, sid)
    assert w.status_of(sid) == "UNDER_REVIEW"
    assert audit(w, sid, "REVIEW_STARTED") == 1


def test_only_a_chair_starts_a_review(w):
    w.conference()
    sid = w.paper()
    with w.refused("br22_chair_only"):
        w.start_review(w.person("Stranger"), sid)
    assert w.status_of(sid) == "SUBMITTED"


def test_revision_preserves_original_reviewers(w):
    sid = under_review(w, reviews=3, k=3)

    first = w.run(
        """
        SELECT reviewer_id
        FROM core.review_assignment
        WHERE submission_id = %s AND round = 1
        ORDER BY reviewer_id
        """,
        sid
    )

    w.decide(w.chair, sid, "REVISION_REQUESTED")
    w.status(sid, "REVISED")
    w.start_review(w.chair, sid)

    second = w.run(
        """
        SELECT reviewer_id
        FROM core.review_assignment
        WHERE submission_id = %s AND round = 2
        ORDER BY reviewer_id
        """,
        sid
    )

    assert first == second
    assert len(second) == 3

    for (reviewer,) in second:
        assert w.one(
            "SELECT core.fn_t2_reviewer_load(%s, %s)",
            w.conf, reviewer
        ) == 1


def test_repeated_review_start_is_idempotent(w):
    sid = under_review(w, reviews=3, k=3)

    w.decide(w.chair, sid, "REVISION_REQUESTED")
    w.status(sid, "REVISED")

    w.start_review(w.chair, sid)
    w.start_review(w.chair, sid)

    assert w.count(
        """
        SELECT count(*)
        FROM core.review_assignment
        WHERE submission_id = %s AND round = 2
        """,
        sid
    ) == 3

    assert audit(w, sid, "REVIEW_STARTED") == 1


def test_revision_assignment_conflict_rolls_back(w):
    sid = under_review(w, reviews=3, k=3)

    w.decide(w.chair, sid, "REVISION_REQUESTED")
    w.status(sid, "REVISED")

    reviewer = w.one(
        """
        SELECT reviewer_id
        FROM core.review_assignment
        WHERE submission_id = %s AND round = 1
        ORDER BY assignment_id DESC
        LIMIT 1
        """,
        sid
    )

    w.conn.execute(
        """
        INSERT INTO core.declared_conflict (
            person_a, person_b, reason
        )
        VALUES (%s, %s, 'Newly declared conflict')
        """,
        (reviewer, w.authors[0])
    )

    with w.refused("br14_revision_conflict"):
        w.start_review(w.chair, sid)

    assert w.status_of(sid) == "REVISED"

    assert w.count(
        """
        SELECT count(*)
        FROM core.review_assignment
        WHERE submission_id = %s AND round = 2
        """,
        sid
    ) == 0

    assert audit(w, sid, "REVIEW_STARTED") == 0
