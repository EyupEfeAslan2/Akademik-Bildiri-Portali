
import uuid

import psycopg
import pytest

from tests.t2.test_t2_conference_conflict import (
    create_person,
    world as conference
)


def create_reviewer(
    conn, conference, accept=True
):
    conference_id, chair_id, _ = conference
    reviewer_id = create_person(conn)

    token = conn.execute(
        """
        SELECT core.fn_t2_invite_member(
            %s, %s, %s
        )
        """,
        (conference_id, reviewer_id, chair_id)
    ).fetchone()[0]

    if accept is not None:
        conn.execute(
            """
            SELECT core.fn_t2_respond_invitation(
                %s, %s, %s, %s
            )
            """,
            (
                conference_id,
                reviewer_id,
                token,
                accept
            )
        )

    return reviewer_id


def create_submission(conn, conference, author_id):
    _, chair_id, track_id = conference
    key = uuid.uuid4().hex

    institution_id = conn.execute(
        """
        INSERT INTO core.institution (name, country)
        VALUES (%s, 'Türkiye')
        RETURNING institution_id
        """,
        (f"Test University {key}",)
    ).fetchone()[0]

    if conn.execute(
        """
        SELECT core.fn_t1_due_at(
            %s, 'SUBMISSION'
        )
        """,
        (track_id,)
    ).fetchone()[0] is None:
        conn.execute(
            """
            INSERT INTO core.track_deadline (
                track_id, deadline_type,
                due_at, changed_by
            )
            VALUES (
                %s, 'SUBMISSION',
                NOW() + INTERVAL '10 days', %s
            )
            """,
            (track_id, chair_id)
        )

    submission_id = conn.execute(
        """
        INSERT INTO core.submission (
            track_id, title, abstract,
            status, idempotency_key,
            corresponding_author_id
        )
        VALUES (
            %s, %s, %s, 'SUBMITTED', %s, %s
        )
        RETURNING submission_id
        """,
        (
            track_id,
            f"Test Paper {key}",
            "Test abstract",
            uuid.UUID(key),
            author_id
        )
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.authorship (
            submission_id, person_id,
            author_order, contribution_share,
            institution_id
        )
        VALUES (%s, %s, 1, 100, %s)
        """,
        (
            submission_id,
            author_id,
            institution_id
        )
    )

    file_hash = uuid.uuid4().hex * 2

    conn.execute(
        """
        INSERT INTO core.submission_version (
            submission_id, version_no,
            file_path, file_hash
        )
        VALUES (%s, 1, %s, %s)
        """,
        (
            submission_id,
            file_hash + ".pdf",
            file_hash
        )
    )

    return submission_id


def assign(
    conn,
    submission_id,
    reviewer_id,
    chair_id,
    round_no=1,
    additional=False,
    reason=None
):
    return conn.execute(
        """
        INSERT INTO core.review_assignment (
            submission_id,
            reviewer_id,
            assigned_by,
            round,
            is_additional,
            reason,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, 'ASSIGNED')
        RETURNING assignment_id
        """,
        (
            submission_id,
            reviewer_id,
            chair_id,
            round_no,
            additional,
            reason
        )
    ).fetchone()[0]


@pytest.fixture
def paper(conn, conference):
    author_id = create_person(conn)

    submission_id = create_submission(
        conn, conference, author_id
    )

    return submission_id, author_id


# IK-12: Unaccepted invitations
@pytest.mark.parametrize("accept", [None, False])
def test_unaccepted_reviewer(
    conn, conference, paper, accept
):
    _, chair_id, _ = conference
    submission_id, _ = paper

    reviewer_id = create_reviewer(
        conn, conference, accept
    )

    with pytest.raises(
        psycopg.Error,
        match="Reviewer invitation must be accepted"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                reviewer_id, chair_id
            )


# IK-13: Own authorship
def test_self_assignment(conn, conference):
    _, chair_id, _ = conference

    reviewer_id = create_reviewer(
        conn, conference
    )

    submission_id = create_submission(
        conn, conference, reviewer_id
    )

    with pytest.raises(
        psycopg.Error,
        match="SELF_AUTHORSHIP"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                reviewer_id, chair_id
            )


# IK-14: Declared conflict in both directions
@pytest.mark.parametrize("reverse", [False, True])
def test_declared_conflict(
    conn, conference, paper, reverse
):
    _, chair_id, _ = conference
    submission_id, author_id = paper

    reviewer_id = create_reviewer(
        conn, conference
    )

    pair = (
        (author_id, reviewer_id)
        if reverse
        else (reviewer_id, author_id)
    )

    conn.execute(
        """
        INSERT INTO core.declared_conflict (
            person_a, person_b, reason
        )
        VALUES (%s, %s, 'Test conflict')
        """,
        pair
    )

    with pytest.raises(
        psycopg.Error,
        match="DECLARED_CONFLICT"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                reviewer_id, chair_id
            )


# IK-14: Recent and old co-authorship
@pytest.mark.parametrize(
    "years_ago, should_reject",
    [(1, True), (3, True), (4, False)]
)
def test_coauthorship_conflict(
    conn, conference, paper,
    years_ago, should_reject
):
    _, chair_id, _ = conference
    submission_id, author_id = paper

    reviewer_id = create_reviewer(
        conn, conference
    )

    publication_id = conn.execute(
        """
        INSERT INTO core.publication (
            title, year, source
        )
        VALUES (
            'Test Publication',
            EXTRACT(YEAR FROM CURRENT_DATE)::INT - %s,
            'TEST'
        )
        RETURNING publication_id
        """,
        (years_ago,)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.publication_author (
            publication_id, person_id
        )
        VALUES (%s, %s), (%s, %s)
        """,
        (
            publication_id, author_id,
            publication_id, reviewer_id
        )
    )

    if should_reject:
        with pytest.raises(
            psycopg.Error,
            match="RECENT_COAUTHORSHIP"
        ):
            with conn.transaction():
                assign(
                    conn, submission_id,
                    reviewer_id, chair_id
                )
    else:
        assert assign(
            conn, submission_id,
            reviewer_id, chair_id
        ) > 0


# IK-15: Duplicate assignment
def test_duplicate_assignment(
    conn, conference, paper
):
    _, chair_id, _ = conference
    submission_id, _ = paper

    reviewer_id = create_reviewer(
        conn, conference
    )

    assign(
        conn, submission_id,
        reviewer_id, chair_id
    )

    with pytest.raises(
        psycopg.Error,
        match="Reviewer already assigned"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                reviewer_id, chair_id
            )


# IK-15: Same reviewer in the second round
def test_second_round_assignment(
    conn, conference, paper
):
    _, chair_id, _ = conference
    submission_id, _ = paper

    reviewer_id = create_reviewer(
        conn, conference
    )

    first = assign(
        conn, submission_id,
        reviewer_id, chair_id, round_no=1
    )

    second = assign(
        conn, submission_id,
        reviewer_id, chair_id, round_no=2
    )

    assert first != second


# IK-16 and IK-29: Normal and extra assignments
def test_normal_and_additional_limits(
    conn, conference, paper
):
    _, chair_id, _ = conference
    submission_id, _ = paper

    for _ in range(3):
        reviewer_id = create_reviewer(
            conn, conference
        )

        assign(
            conn, submission_id,
            reviewer_id, chair_id
        )

    fourth = create_reviewer(
        conn, conference
    )

    with pytest.raises(
        psycopg.Error,
        match="Normal reviewer limit K reached"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                fourth, chair_id
            )

    with pytest.raises(
        psycopg.Error,
        match="Additional assignment requires a reason"
    ):
        with conn.transaction():
            assign(
                conn, submission_id,
                fourth, chair_id,
                additional=True
            )

    assert assign(
        conn, submission_id,
        fourth, chair_id,
        additional=True,
        reason="Additional expert opinion required"
    ) > 0


# IK-17: Reviewer workload limit
def test_reviewer_load_limit(conn, conference):
    conference_id, chair_id, _ = conference

    reviewer_id = create_reviewer(
        conn, conference
    )

    author_id = create_person(conn)

    for _ in range(5):
        submission_id = create_submission(
            conn, conference, author_id
        )

        assign(
            conn, submission_id,
            reviewer_id, chair_id
        )

    sixth = create_submission(
        conn, conference, author_id
    )

    with pytest.raises(
        psycopg.Error,
        match="Reviewer workload limit reached"
    ):
        with conn.transaction():
            assign(
                conn, sixth,
                reviewer_id, chair_id
            )

    load = conn.execute(
        """
        SELECT core.fn_t2_reviewer_load(%s, %s)
        """,
        (conference_id, reviewer_id)
    ).fetchone()[0]

    assert load == 5
