"""T3 test setup: one finished review, built inside the test's transaction
(rolled back at the end, so nothing is left behind)."""
import uuid

import pytest


@pytest.fixture
def review(conn):
    """Creates a conference, a criterion (1 to 5), a paper, a reviewer,
    an assignment and a review. Returns their ids."""
    one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]

    chair = one("INSERT INTO core.person (full_name) VALUES ('Chair') RETURNING person_id")
    author = one("INSERT INTO core.person (full_name) VALUES ('Author') RETURNING person_id")
    reviewer = one("INSERT INTO core.person (full_name) VALUES ('Reviewer') RETURNING person_id")

    conf = one("INSERT INTO core.conference (name, year, created_by) "
               "VALUES ('Conf', 2027, %s) RETURNING conference_id", chair)
    conn.execute("INSERT INTO core.conference_policy (conference_id, changed_by) "
                 "VALUES (%s, %s)", (conf, chair))
    criterion = one("INSERT INTO core.criterion (conference_id, name, min_score, max_score) "
                    "VALUES (%s, 'Originality', 1, 5) RETURNING criterion_id", conf)
    track = one("INSERT INTO core.track (conference_id, name) "
                "VALUES (%s, 'Databases') RETURNING track_id", conf)
    conn.execute("INSERT INTO core.track_deadline (track_id, deadline_type, due_at, changed_by) "
                 "VALUES (%s, 'SUBMISSION', now() + interval '1 day', %s)", (track, chair))

    paper = one("INSERT INTO core.submission (track_id, title, abstract, idempotency_key, "
                "corresponding_author_id) VALUES (%s, 'Paper', 'Abstract', %s, %s) "
                "RETURNING submission_id", track, uuid.uuid4(), author)
    conn.execute("INSERT INTO core.authorship VALUES (%s, %s, 1, 100)", (paper, author))
    conn.execute("INSERT INTO core.submission_version (submission_id, version_no, file_path, "
                 "file_hash) VALUES (%s, 1, 'p.pdf', %s)", (paper, uuid.uuid4().hex * 2))

    # Valid memberships required by T2 assignment rules.
    conn.execute(
        """
        INSERT INTO core.conference_member (
            conference_id, person_id, role,
            invitation_status, responded_at
        )
        VALUES (%s, %s, 'CHAIR', 'ACCEPTED', NOW()),
               (%s, %s, 'REVIEWER', 'ACCEPTED', NOW())
        """,
        (conf, chair, conf, reviewer)
    )

    conn.execute(
        "UPDATE core.submission SET status = 'UNDER_REVIEW' WHERE submission_id = %s",
        (paper,)
    )
    assignment = one("INSERT INTO core.review_assignment (submission_id, reviewer_id, assigned_by) "
                     "VALUES (%s, %s, %s) RETURNING assignment_id", paper, reviewer, chair)
    conn.execute("INSERT INTO core.review (assignment_id, version_no, recommendation, confidence) "
                 "VALUES (%s, 1, 1, 4)", (assignment,))

    return {"chair": chair, "author": author, "reviewer": reviewer, "conference": conf,
            "criterion": criterion, "track": track, "paper": paper, "assignment": assignment}