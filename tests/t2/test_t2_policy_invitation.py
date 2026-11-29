
"""T2: Policy, deadline and invitation integration tests."""

import uuid

import psycopg
import pytest

from psycopg import sql


def person(conn):
    key = uuid.uuid4().hex

    pid = conn.execute(
        """
        INSERT INTO core.person (full_name)
        VALUES (%s)
        RETURNING person_id
        """,
        (f"Test Person {key}",)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.person_email (
            email, person_id, is_primary
        )
        VALUES (%s, %s, TRUE)
        """,
        (f"{key}@example.com", pid)
    )

    return pid


@pytest.fixture
def base(conn):
    """Independent fixture without T3 dependencies."""

    chair = person(conn)

    cid = conn.execute(
        """
        INSERT INTO core.conference (
            name, year, created_by
        )
        VALUES ('T2 Integration Test', 2026, %s)
        RETURNING conference_id
        """,
        (chair,)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.conference_policy (
            conference_id, changed_by
        )
        VALUES (%s, %s)
        """,
        (cid, chair)
    )

    conn.execute(
        """
        INSERT INTO core.conference_member (
            conference_id,
            person_id,
            role,
            invitation_status,
            responded_at
        )
        VALUES (%s, %s, 'CHAIR', 'ACCEPTED', NOW())
        """,
        (cid, chair)
    )

    tid = conn.execute(
        """
        INSERT INTO core.track (
            conference_id, name
        )
        VALUES (%s, 'Software Engineering')
        RETURNING track_id
        """,
        (cid,)
    ).fetchone()[0]

    return cid, chair, tid


def current_policy(conn, cid):
    return conn.execute(
        """
        SELECT k, l, n, max_revision_rounds,
               grace_minutes, max_pdf_mb
        FROM core.fn_t2_get_current_policy(%s)
        """,
        (cid,)
    ).fetchone()


def update_policy(conn, cid, chair, grace=None, pdf=None):
    return conn.execute(
        """
        SELECT core.fn_t2_update_policy(
            %s, %s, 4, 6, 3, 1, %s, %s
        )
        """,
        (cid, chair, grace, pdf)
    ).fetchone()[0]


def set_deadline(conn, tid, chair, days, kind="SUBMISSION"):
    return conn.execute(
        """
        SELECT core.fn_t2_set_deadline(
            %s,
            %s,
            NOW() + make_interval(days => %s),
            %s
        )
        """,
        (tid, kind, days, chair)
    ).fetchone()[0]


# POLICY TESTS

def test_policy_defaults(conn, base):
    cid, _, _ = base

    assert current_policy(conn, cid) == (
        3, 5, 3, 1, 0, 10
    )


def test_policy_update_and_history(conn, base):
    cid, chair, _ = base

    update_policy(conn, cid, chair, 15, 20)

    assert current_policy(conn, cid) == (
        4, 6, 3, 1, 15, 20
    )

    rows = conn.execute(
        """
        SELECT k, l, grace_minutes, max_pdf_mb
        FROM core.conference_policy
        WHERE conference_id = %s
        ORDER BY valid_from
        """,
        (cid,)
    ).fetchall()

    assert rows == [
        (3, 5, 0, 10),
        (4, 6, 15, 20)
    ]


def test_optional_policy_values_preserved(conn, base):
    cid, chair, _ = base

    update_policy(conn, cid, chair, 15, 20)
    update_policy(conn, cid, chair)

    assert current_policy(conn, cid)[4:] == (15, 20)


def test_unauthorized_policy_update(conn, base):
    cid, _, _ = base
    outsider = person(conn)

    with pytest.raises(
        psycopg.errors.RaiseException,
        match="Only an accepted chair"
    ):
        with conn.transaction():
            update_policy(conn, cid, outsider)

    assert current_policy(conn, cid) == (
        3, 5, 3, 1, 0, 10
    )


@pytest.mark.parametrize(
    "grace,pdf",
    [(-1, 10), (0, 0)]
)
def test_invalid_policy_values(conn, base, grace, pdf):
    cid, chair, _ = base

    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            update_policy(conn, cid, chair, grace, pdf)


# DEADLINE TESTS

def test_deadline_extension(conn, base):
    _, chair, tid = base

    set_deadline(conn, tid, chair, 10)
    set_deadline(conn, tid, chair, 20)

    rows = conn.execute(
        """
        SELECT due_at
        FROM core.track_deadline
        WHERE track_id = %s
        ORDER BY valid_from
        """,
        (tid,)
    ).fetchall()

    assert len(rows) == 2
    assert rows[1][0] > rows[0][0]

    current = conn.execute(
        """
        SELECT core.fn_t2_get_current_deadline(
            %s, 'SUBMISSION'
        )
        """,
        (tid,)
    ).fetchone()[0]

    assert current == rows[1][0]


def test_deadline_cannot_be_shortened(conn, base):
    _, chair, tid = base

    set_deadline(conn, tid, chair, 20)

    with pytest.raises(
        psycopg.errors.RaiseException,
        match="New deadline must be later"
    ):
        with conn.transaction():
            set_deadline(conn, tid, chair, 10)


def test_invalid_deadline_type(conn, base):
    _, chair, tid = base

    with pytest.raises(
        psycopg.errors.RaiseException,
        match="Invalid deadline type"
    ):
        with conn.transaction():
            set_deadline(
                conn, tid, chair, 10, "INVALID"
            )


# HISTORY PROTECTION TESTS

@pytest.mark.parametrize(
    "operation",
    ["UPDATE", "DELETE", "TRUNCATE"]
)
@pytest.mark.parametrize(
    "table",
    ["conference_policy", "track_deadline"]
)
def test_history_protection(conn, base, operation, table):
    cid, chair, tid = base

    set_deadline(conn, tid, chair, 10)

    name = sql.Identifier("core", table)

    if table == "conference_policy":
        key = "conference_id"
        value = cid
    else:
        key = "track_id"
        value = tid

    column = sql.Identifier(key)

    if operation == "UPDATE":
        query = sql.SQL(
            "UPDATE {} SET {} = {} WHERE {} = %s"
        ).format(name, column, column, column)

        params = (value,)

    elif operation == "DELETE":
        query = sql.SQL(
            "DELETE FROM {} WHERE {} = %s"
        ).format(name, column)

        params = (value,)

    else:
        query = sql.SQL(
            "TRUNCATE TABLE {}"
        ).format(name)

        params = ()

    with pytest.raises(
        psycopg.errors.RaiseException,
        match="Historical records"
    ):
        with conn.transaction():
            conn.execute(query, params)


# INVITATION TESTS

@pytest.fixture
def invite(conn, base):
    cid, chair, _ = base
    reviewer = person(conn)

    token = conn.execute(
        """
        SELECT core.fn_t2_invite_member(
            %s, %s, %s
        )
        """,
        (cid, reviewer, chair)
    ).fetchone()[0]

    return cid, reviewer, token


def respond(conn, invite, accept):
    cid, reviewer, token = invite

    return conn.execute(
        """
        SELECT core.fn_t2_respond_invitation(
            %s, %s, %s, %s
        )
        """,
        (cid, reviewer, token, accept)
    ).fetchone()[0]


def member_state(conn, invite):
    cid, reviewer, _ = invite

    return conn.execute(
        """
        SELECT invitation_status, invite_token_hash
        FROM core.conference_member
        WHERE conference_id = %s
          AND person_id = %s
        """,
        (cid, reviewer)
    ).fetchone()


def test_invitation_token_is_hashed(conn, invite):
    _, _, token = invite

    status, stored_hash = member_state(conn, invite)

    expected_hash = conn.execute(
        "SELECT core.fn_t2_token_hash(%s)",
        (token,)
    ).fetchone()[0]

    assert status == "INVITED"
    assert stored_hash == expected_hash
    assert stored_hash != token
    assert len(stored_hash) == 64


@pytest.mark.parametrize(
    "accept,expected",
    [(True, "ACCEPTED"), (False, "DECLINED")]
)
def test_invitation_response(conn, invite, accept, expected):
    assert respond(conn, invite, accept) == expected

    assert member_state(conn, invite) == (
        expected, None
    )


def test_invitation_reuse(conn, invite):
    respond(conn, invite, True)

    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            respond(conn, invite, True)

    assert member_state(conn, invite) == (
        "ACCEPTED", None
    )


def test_invalid_invitation_token(conn, invite):
    cid, reviewer, token = invite

    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            respond(
                conn,
                (cid, reviewer, token + "invalid"),
                True
            )

    assert member_state(conn, invite)[0] == "INVITED"


def test_expired_invitation(conn, invite):
    cid, reviewer, _ = invite

    conn.execute(
        """
        UPDATE core.conference_member
        SET token_expires_at =
            NOW() - INTERVAL '1 hour'
        WHERE conference_id = %s
          AND person_id = %s
        """,
        (cid, reviewer)
    )

    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            respond(conn, invite, True)

    assert member_state(conn, invite)[0] == "INVITED"


def test_unauthorized_invitation(conn, base):
    cid, _, _ = base

    outsider = person(conn)
    reviewer = person(conn)

    with pytest.raises(
        psycopg.errors.RaiseException,
        match="Only an accepted chair"
    ):
        with conn.transaction():
            conn.execute(
                """
                SELECT core.fn_t2_invite_member(
                    %s, %s, %s
                )
                """,
                (cid, reviewer, outsider)
            )

    count = conn.execute(
        """
        SELECT COUNT(*)
        FROM core.conference_member
        WHERE conference_id = %s
          AND person_id = %s
        """,
        (cid, reviewer)
    ).fetchone()[0]

    assert count == 0


# INDEPENDENT REPORTING TESTS

def test_deadline_history_report(conn, base):
    cid, chair, tid = base

    set_deadline(conn, tid, chair, 10)

    initial = conn.execute(
        """
        SELECT *
        FROM core.fn_t2_deadline_history(%s)
        """,
        (cid,)
    ).fetchall()

    assert initial == []

    changed_at = set_deadline(
        conn, tid, chair, 20
    )

    history = conn.execute(
        """
        SELECT track_id,
               deadline_type,
               old_due_at,
               new_due_at,
               changed_by,
               changed_at
        FROM core.fn_t2_deadline_history(%s)
        """,
        (cid,)
    ).fetchall()

    assert len(history) == 1

    track, kind, old, new, actor, recorded = history[0]

    assert track == tid
    assert kind == "SUBMISSION"
    assert (new - old).days == 10
    assert actor == chair
    assert recorded == changed_at


def test_workload_report_empty(conn, base):
    cid, _, _ = base

    rows = conn.execute(
        """
        SELECT *
        FROM core.fn_t2_workload_report(%s)
        """,
        (cid,)
    ).fetchall()

    assert rows == []


def test_workload_report_membership(conn, invite):
    cid, reviewer, _ = invite

    # Invited reviewer must not appear yet.
    rows = conn.execute(
        """
        SELECT *
        FROM core.fn_t2_workload_report(%s)
        """,
        (cid,)
    ).fetchall()

    assert rows == []

    respond(conn, invite, True)

    rows = conn.execute(
        """
        SELECT reviewer_id,
               current_load,
               max_load,
               remaining_capacity
        FROM core.fn_t2_workload_report(%s)
        """,
        (cid,)
    ).fetchall()

    assert rows == [
        (reviewer, 0, 5, 5)
    ]


def test_workload_personal_limit(conn, invite):
    cid, reviewer, _ = invite

    respond(conn, invite, True)

    conn.execute(
        """
        UPDATE core.conference_member
        SET personal_max_load = 2
        WHERE conference_id = %s
          AND person_id = %s
        """,
        (cid, reviewer)
    )

    rows = conn.execute(
        """
        SELECT reviewer_id,
               current_load,
               max_load,
               remaining_capacity
        FROM core.fn_t2_workload_report(%s)
        """,
        (cid,)
    ).fetchall()

    assert rows == [
        (reviewer, 0, 2, 2)
    ]


def test_workload_with_assignment(conn, base):
    cid, chair, tid = base

    author = person(conn)
    reviewer = person(conn)

    token = conn.execute(
        """
        SELECT core.fn_t2_invite_member(
            %s, %s, %s
        )
        """,
        (cid, reviewer, chair)
    ).fetchone()[0]

    respond(
        conn,
        (cid, reviewer, token),
        True
    )

    # Prepare a valid T1 deadline for test data.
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
            track_id,
            title,
            abstract,
            idempotency_key,
            corresponding_author_id
        )
        VALUES (
            %s, 'Test Paper',
            'Test Abstract', %s, %s
        )
        RETURNING submission_id
        """,
        (tid, uuid.uuid4(), author)
    ).fetchone()[0]

    conn.execute(
        """
        INSERT INTO core.authorship (
            submission_id,
            person_id,
            author_order,
            contribution_share
        )
        VALUES (%s, %s, 1, 100)
        """,
        (sid, author)
    )

    file_hash = uuid.uuid4().hex * 2

    conn.execute(
        """
        INSERT INTO core.submission_version (
            submission_id,
            version_no,
            file_path,
            file_hash
        )
        VALUES (%s, 1, %s, %s)
        """,
        (sid, file_hash + ".pdf", file_hash)
    )

    # Validate T1 deferred constraints too.
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")

    # Assignment fixture for testing reporting.
    conn.execute(
        """
        INSERT INTO core.review_assignment (
            submission_id,
            reviewer_id,
            round,
            assigned_by,
            status
        )
        VALUES (%s, %s, 1, %s, 'ASSIGNED')
        """,
        (sid, reviewer, chair)
    )

    load = conn.execute(
        """
        SELECT core.fn_t2_reviewer_load(
            %s, %s
        )
        """,
        (cid, reviewer)
    ).fetchone()[0]

    assert load == 1

    rows = conn.execute(
        """
        SELECT reviewer_id,
               current_load,
               max_load,
               remaining_capacity
        FROM core.fn_t2_workload_report(%s)
        """,
        (cid,)
    ).fetchall()

    assert rows == [
        (reviewer, 1, 5, 4)
    ]
