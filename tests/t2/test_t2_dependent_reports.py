import uuid

from tests.t2.test_t2_assignment import (
    conference,
    create_person,
    create_reviewer,
    create_submission,
    assign
)


def eligible(conn, sid, round_no=1):
    return conn.execute(
        """
        SELECT reviewer_id, topic_match,
               current_load, max_load
        FROM core.fn_t2_eligible_reviewers(%s, %s)
        """,
        (sid, round_no)
    ).fetchall()


def under_reviewed(conn, cid):
    return conn.execute(
        """
        SELECT submission_id, completed_reviews,
               required_reviews, missing_reviews
        FROM core.fn_t2_under_reviewed(%s, 1)
        """,
        (cid,)
    ).fetchall()


def create_topic(conn):
    return conn.execute(
        """
        INSERT INTO core.topic (name)
        VALUES (%s)
        RETURNING topic_id
        """,
        ("Topic " + uuid.uuid4().hex,)
    ).fetchone()[0]


def test_eligible_reviewer_ranking(conn, conference):
    cid, chair, _ = conference

    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    a = create_reviewer(conn, conference)
    b = create_reviewer(conn, conference)
    c = create_reviewer(conn, conference)

    t1 = create_topic(conn)
    t2 = create_topic(conn)

    conn.execute(
        """
        INSERT INTO core.submission_topic
            (submission_id, topic_id)
        VALUES (%s, %s), (%s, %s)
        """,
        (sid, t1, sid, t2)
    )

    for reviewer, topic in [
        (a, t1), (a, t2),
        (b, t1), (c, t1)
    ]:
        conn.execute(
            """
            INSERT INTO core.reviewer_topic
                (person_id, topic_id)
            VALUES (%s, %s)
            """,
            (reviewer, topic)
        )

    other = create_submission(
        conn, conference, author
    )

    assign(conn, other, c, chair)

    assert eligible(conn, sid) == [
        (a, 2, 0, 5),
        (b, 1, 0, 5),
        (c, 1, 1, 5)
    ]


def test_ineligible_reviewers_excluded(conn, conference):
    cid, chair, _ = conference

    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    valid = create_reviewer(conn, conference)

    create_reviewer(
        conn, conference, accept=None
    )

    create_reviewer(
        conn, conference, accept=False
    )

    conflicted = create_reviewer(conn, conference)
    assigned = create_reviewer(conn, conference)
    full = create_reviewer(conn, conference)

    conn.execute(
        """
        INSERT INTO core.declared_conflict
            (person_a, person_b, reason)
        VALUES (%s, %s, 'Test conflict')
        """,
        (author, conflicted)
    )

    assign(conn, sid, assigned, chair)

    conn.execute(
        """
        UPDATE core.conference_member
        SET personal_max_load = 1
        WHERE conference_id = %s
          AND person_id = %s
        """,
        (cid, full)
    )

    other = create_submission(
        conn, conference, author
    )

    assign(conn, other, full, chair)

    assert eligible(conn, sid) == [
        (valid, 0, 0, 5)
    ]


def test_invalid_round_not_eligible(conn, conference):
    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    create_reviewer(conn, conference)

    assert eligible(conn, sid, 1)
    assert eligible(conn, sid, 0) == []
    assert eligible(conn, sid, 3) == []


def test_under_reviewed_counts(conn, conference):
    cid, chair, _ = conference

    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    assert under_reviewed(conn, cid) == [
        (sid, 0, 3, 3)
    ]

    for count in range(1, 4):
        reviewer = create_reviewer(conn, conference)

        aid = assign(
            conn, sid, reviewer, chair
        )

        # Assignment alone is not a completed review.
        assert under_reviewed(conn, cid) == [
            (sid, count - 1, 3, 4 - count)
        ]

        conn.execute(
            """
            INSERT INTO core.review (
                assignment_id, version_no,
                recommendation, confidence
            )
            VALUES (%s, 1, 1, 4)
            """,
            (aid,)
        )

        if count < 3:
            assert under_reviewed(conn, cid) == [
                (sid, count, 3, 3 - count)
            ]
        else:
            assert under_reviewed(conn, cid) == []


def test_cancelled_review_not_counted(conn, conference):
    cid, chair, _ = conference

    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    reviewer = create_reviewer(conn, conference)
    aid = assign(conn, sid, reviewer, chair)

    conn.execute(
        """
        INSERT INTO core.review (
            assignment_id, version_no,
            recommendation, confidence
        )
        VALUES (%s, 1, 1, 4)
        """,
        (aid,)
    )

    assert under_reviewed(conn, cid) == [
        (sid, 1, 3, 2)
    ]

    conn.execute(
        """
        UPDATE core.review_assignment
        SET status = 'CANCELLED'
        WHERE assignment_id = %s
        """,
        (aid,)
    )

    assert under_reviewed(conn, cid) == [
        (sid, 0, 3, 3)
    ]
