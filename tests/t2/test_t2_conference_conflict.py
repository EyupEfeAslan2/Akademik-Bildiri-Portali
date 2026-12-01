import uuid

import psycopg
import pytest

from psycopg.types.json import Jsonb


def create_person(conn):
    key = uuid.uuid4().hex

    pid = conn.execute(
        """
        INSERT INTO core.person (full_name)
        VALUES (%s)
        RETURNING person_id
        """,
        ("Test Person " + key,)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.person_email
            (person_id, email, is_primary)
        VALUES (%s, %s, TRUE)
        """,
        (pid, key + "@example.com")
    )

    return pid


def create_conference(conn, chair, name, criteria):
    return conn.execute(
        """
        SELECT core.fn_t2_create_conference(
            %s, %s, %s, %s, %s
        )
        """,
        (
            name,
            2027,
            chair,
            ["Databases", "AI"],
            Jsonb(criteria)
        )
    ).fetchone()[0]


@pytest.fixture
def world(conn):
    chair = create_person(conn)

    cid = create_conference(
        conn,
        chair,
        "Integration Conference",
        [
            {
                "name": "Originality",
                "min_score": 1,
                "max_score": 5
            },
            {
                "name": "Quality",
                "min_score": 1,
                "max_score": 10
            }
        ]
    )

    tid = conn.execute(
        """
        SELECT track_id
        FROM core.track
        WHERE conference_id = %s
          AND name = 'Databases'
        """,
        (cid,)
    ).fetchone()[0]

    return cid, chair, tid


@pytest.fixture
def paper(conn, world):
    cid, chair, tid = world
    author = create_person(conn)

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
        (tid, chair)
    )

    sid = conn.execute(
        """
        INSERT INTO core.submission (
            track_id, title, abstract,
            idempotency_key,
            corresponding_author_id
        )
        VALUES (%s, 'Test Paper', 'Abstract', %s, %s)
        RETURNING submission_id
        """,
        (tid, uuid.uuid4(), author)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.authorship (
            submission_id, person_id,
            author_order, contribution_share
        )
        VALUES (%s, %s, 1, 100)
        """,
        (sid, author)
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
        (sid, file_hash + ".pdf", file_hash)
    )

    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")

    return sid, author


def conflict(conn, sid, reviewer):
    return conn.execute(
        """
        SELECT core.fn_t2_conflict_reason(%s, %s)
        """,
        (sid, reviewer)
    ).fetchone()[0]


def test_conference_default_policy(conn, world):
    cid, _, _ = world

    row = conn.execute(
        """
        SELECT k, l, n,
               max_revision_rounds,
               grace_minutes,
               max_pdf_mb
        FROM core.fn_t2_get_current_policy(%s)
        """,
        (cid,)
    ).fetchone()

    assert row == (3, 5, 3, 1, 0, 10)


def test_conference_first_chair(conn, world):
    cid, chair, _ = world

    rows = conn.execute(
        """
        SELECT person_id, role, invitation_status
        FROM core.conference_member
        WHERE conference_id = %s
        """,
        (cid,)
    ).fetchall()

    assert rows == [(chair, "CHAIR", "ACCEPTED")]


def test_conference_tracks_and_criteria(conn, world):
    cid, _, _ = world

    tracks = conn.execute(
        """
        SELECT name FROM core.track
        WHERE conference_id = %s
        ORDER BY name
        """,
        (cid,)
    ).fetchall()

    assert tracks == [("AI",), ("Databases",)]

    criteria = conn.execute(
        """
        SELECT name, min_score, max_score
        FROM core.criterion
        WHERE conference_id = %s
        ORDER BY name
        """,
        (cid,)
    ).fetchall()

    assert criteria == [
        ("Originality", 1, 5),
        ("Quality", 1, 10)
    ]


def test_atomic_conference_rollback(conn):
    chair = create_person(conn)
    name = "Rollback " + uuid.uuid4().hex

    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            create_conference(
                conn,
                chair,
                name,
                [{
                    "name": "Invalid",
                    "min_score": 5,
                    "max_score": 1
                }]
            )

    count = conn.execute(
        """
        SELECT COUNT(*) FROM core.conference
        WHERE name = %s
        """,
        (name,)
    ).fetchone()[0]

    assert count == 0


def test_self_authorship(conn, paper):
    sid, author = paper

    assert conflict(
        conn, sid, author
    ) == "SELF_AUTHORSHIP"


@pytest.mark.parametrize("reverse", [False, True])
def test_declared_conflict(conn, paper, reverse):
    sid, author = paper
    reviewer = create_person(conn)

    pair = (
        (author, reviewer)
        if reverse
        else (reviewer, author)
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

    assert conflict(
        conn, sid, reviewer
    ) == "DECLARED_CONFLICT"


@pytest.mark.parametrize(
    "years_ago, expected",
    [
        (1, "RECENT_COAUTHORSHIP"),
        (3, "RECENT_COAUTHORSHIP"),
        (4, None),
    ]
)
def test_coauthorship(conn, paper, years_ago, expected):
    sid, author = paper
    reviewer = create_person(conn)

    pub = conn.execute(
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
        (pub, author, pub, reviewer)
    )

    assert conflict(conn, sid, reviewer) == expected


def test_no_conflict(conn, paper):
    sid, _ = paper
    reviewer = create_person(conn)

    assert conflict(conn, sid, reviewer) is None

    result = conn.execute(
        """
        SELECT core.fn_t2_has_conflict(%s, %s)
        """,
        (sid, reviewer)
    ).fetchone()[0]

    assert result is False
