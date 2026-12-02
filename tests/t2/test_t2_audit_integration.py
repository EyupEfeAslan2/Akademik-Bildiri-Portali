from tests.t2.test_t2_assignment import (
    conference,
    create_person,
    create_reviewer,
    create_submission,
    assign
)


def test_shared_conflict_function(conn, conference):
    author = create_person(conn)
    reviewer = create_reviewer(conn, conference)
    sid = create_submission(conn, conference, author)

    for person, expected in [
        (author, True),
        (reviewer, False)
    ]:
        row = conn.execute(
            """
            SELECT
                core.fn_t2_has_conflict(%s, %s),
                core.fn_t4_has_conflict(%s, %s)
            """,
            (sid, person, person, sid)
        ).fetchone()

        assert row == (expected, expected)


def test_policy_change_audited(conn, conference):
    cid, chair, _ = conference

    conn.execute(
        """
        SELECT core.fn_t2_update_policy(
            %s, %s, 4, 6, 3, 1
        )
        """,
        (cid, chair)
    )

    row = conn.execute(
        """
        SELECT actor_id,
               old_value->>'k',
               new_value->>'k',
               old_value->>'l',
               new_value->>'l'
        FROM core.audit_log
        WHERE entity_type = 'Conference'
          AND entity_id = %s
          AND action = 'POLICY_CHANGED'
        """,
        (cid,)
    ).fetchone()

    assert row == (chair, "3", "4", "5", "6")


def test_deadline_extension_audited(conn, conference):
    _, chair, tid = conference

    for days in [10, 20]:
        conn.execute(
            """
            SELECT core.fn_t2_set_deadline(
                %s, 'SUBMISSION',
                NOW() + make_interval(days => %s),
                %s
            )
            """,
            (tid, days, chair)
        )

    row = conn.execute(
        """
        SELECT actor_id,
               (new_value->>'due_at')::timestamptz
               - (old_value->>'due_at')::timestamptz
                   = INTERVAL '10 days'
        FROM core.audit_log
        WHERE entity_type = 'Track'
          AND entity_id = %s
          AND action = 'DEADLINE_EXTENDED'
        """,
        (tid,)
    ).fetchone()

    assert row == (chair, True)


def test_additional_assignment_audited(conn, conference):
    _, chair, _ = conference

    author = create_person(conn)
    sid = create_submission(conn, conference, author)

    for _ in range(3):
        reviewer = create_reviewer(conn, conference)
        assign(conn, sid, reviewer, chair)

    extra = create_reviewer(conn, conference)

    aid = conn.execute(
        """
        SELECT core.fn_t2_assign_reviewer(
            %s, %s, %s, 1, TRUE, %s
        )
        """,
        (sid, extra, chair, "Expert opinion required")
    ).fetchone()[0]

    row = conn.execute(
        """
        SELECT actor_id,
               (new_value->>'assignment_id')::bigint,
               (new_value->>'reviewer_id')::bigint,
               new_value->>'reason'
        FROM core.audit_log
        WHERE entity_type = 'Submission'
          AND entity_id = %s
          AND action = 'ADDITIONAL_REVIEWER_ASSIGNED'
        """,
        (sid,)
    ).fetchone()

    assert row == (
        chair, aid, extra, "Expert opinion required"
    )
