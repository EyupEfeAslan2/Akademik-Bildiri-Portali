"""T4 test setup: builds conferences, papers and reviews inside the test's own
transaction (the `conn` fixture rolls everything back at the end).

`refused(constraint)` checks that the database refuses something, by the
CONSTRAINT name the trigger or function raised, and undoes only that step
(a savepoint), so the rest of the test can go on.
"""
import uuid
from contextlib import contextmanager

import psycopg
import pytest


@contextmanager
def _refused(conn, constraint):
    with pytest.raises(psycopg.Error) as info:
        with conn.transaction():  # savepoint: only the refused step is undone
            yield
    assert info.value.diag.constraint_name == constraint, info.value


class World:
    """Creates the rows a test needs. Every call writes inside `conn`."""

    def __init__(self, conn):
        self.conn = conn

    def refused(self, constraint):
        """with w.refused('br22_chair_only'): ...  -- the database must refuse."""
        return _refused(self.conn, constraint)

    def one(self, sql, *params):
        return self.conn.execute(sql, params).fetchone()[0]

    def run(self, sql, *params):
        return self.conn.execute(sql, params).fetchall()

    def person(self, name="Person"):
        pid = self.one("INSERT INTO core.person (full_name) VALUES (%s) RETURNING person_id",
                       name)
        self.conn.execute("INSERT INTO core.person_email (email, person_id, is_primary) "
                          "VALUES (%s, %s, true)", (f"{uuid.uuid4().hex}@test.edu", pid))
        return pid

    def conference(self, k=3, n=3, max_revisions=1, year=2027):
        """A conference with one accepted chair and one track open for a day."""
        self.chair = self.person("Chair")
        self.conf = self.one("INSERT INTO core.conference (name, year, created_by) "
                             "VALUES ('Conf', %s, %s) RETURNING conference_id", year, self.chair)
        self.conn.execute(
            "INSERT INTO core.conference_policy (conference_id, changed_by, k, n, "
            "max_revision_rounds) VALUES (%s, %s, %s, %s, %s)",
            (self.conf, self.chair, k, n, max_revisions))
        self.conn.execute("INSERT INTO core.conference_member (conference_id, person_id, role, "
                          "invitation_status) VALUES (%s, %s, 'CHAIR', 'ACCEPTED')",
                          (self.conf, self.chair))
        self.track = self.one("INSERT INTO core.track (conference_id, name) "
                              "VALUES (%s, 'Databases') RETURNING track_id", self.conf)
        self.conn.execute("INSERT INTO core.track_deadline (track_id, deadline_type, due_at, "
                          "changed_by) VALUES (%s, 'SUBMISSION', now() + interval '1 day', %s)",
                          (self.track, self.chair))
        return self.conf

    def paper(self, authors=None):
        """A submission with the given author ids (default: one new author).
        Without a conference() call first, a default conference is made."""
        if not hasattr(self, "track"):
            self.conference()
        authors = authors or [self.person("Author")]
        sid = self.one(
            "INSERT INTO core.submission (track_id, title, abstract, idempotency_key, "
            "corresponding_author_id) VALUES (%s, 'Paper', 'Abstract', %s, %s) "
            "RETURNING submission_id", self.track, uuid.uuid4(), authors[0])
        share = 100 // len(authors)
        for order, person in enumerate(authors, start=1):
            self.conn.execute("INSERT INTO core.authorship (submission_id, person_id, "
                              "author_order, contribution_share) VALUES (%s, %s, %s, %s)",
                              (sid, person, order, share if order < len(authors)
                               else 100 - share * (len(authors) - 1)))
        self.conn.execute("INSERT INTO core.submission_version (submission_id, version_no, "
                          "file_path, file_hash) VALUES (%s, 1, 'p.pdf', %s)",
                          (sid, uuid.uuid4().hex * 2))
        self.authors = authors
        return sid

    def reviews(self, sid, count, round_no=1):
        """`count` completed reviews of submission `sid` in round `round_no`."""
        if round_no == 2:
            assignments = self.run(
                """
                SELECT assignment_id
                FROM core.review_assignment
                WHERE submission_id = %s
                  AND round = 2
                  AND status <> 'CANCELLED'
                ORDER BY assignment_id
                """,
                sid
            )

            assert len(assignments) >= count

            version = self.one(
                """
                SELECT max(version_no)
                FROM core.submission_version
                WHERE submission_id = %s
                """,
                sid
            )

            for (assignment,) in assignments[:count]:
                self.conn.execute(
                    """
                    INSERT INTO core.review (
                        assignment_id, version_no,
                        recommendation, confidence
                    )
                    VALUES (%s, %s, 1, 4)
                    """,
                    (assignment, version)
                )

            return

        for _ in range(count):
            reviewer = self.person("Reviewer")
            self.conn.execute(
                """
                INSERT INTO core.conference_member (
                    conference_id, person_id, role,
                    invitation_status, responded_at
                )
                VALUES (%s, %s, 'REVIEWER', 'ACCEPTED', NOW())
                """,
                (self.conf, reviewer)
            )
            assignment = self.one(
                "INSERT INTO core.review_assignment (submission_id, reviewer_id, round, "
                "assigned_by) VALUES (%s, %s, %s, %s) RETURNING assignment_id",
                sid, reviewer, round_no, self.chair)
            self.conn.execute("INSERT INTO core.review (assignment_id, version_no, "
                              "recommendation, confidence) VALUES (%s, 1, 1, 4)", (assignment,))

    def status(self, sid, new_status):
        self.conn.execute("UPDATE core.submission SET status = %s WHERE submission_id = %s",
                          (new_status, sid))

    def status_of(self, sid):
        return self.one("SELECT status FROM core.submission WHERE submission_id = %s", sid)

    def decide(self, actor, sid, decision, justification=None):
        return self.one("SELECT core.fn_t4_record_decision(%s, %s, %s, %s)",
                        actor, sid, decision, justification)

    def start_review(self, actor, sid):
        self.conn.execute("SELECT core.fn_t4_start_review(%s, %s)", (actor, sid))

    def count(self, sql, *params):
        return self.one(sql, *params)


@pytest.fixture
def w(conn):
    return World(conn)
