"""The T4 backend: decision, start review, notifications and audit log.
Runs on its own temporary database, because the API really commits."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

import manage
from backend.app import db
from backend.app.auth import make_token
from backend.app.main import app
from tests.conftest import URL

TEST_DB = "portal_t4_test"


@pytest.fixture(scope="module")
def db_url():
    admin = psycopg.connect(URL, autocommit=True)
    admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {TEST_DB}")
    url = URL.rsplit("/", 1)[0] + "/" + TEST_DB
    old, manage.URL = manage.URL, url
    try:
        manage.migrate()
    finally:
        manage.URL = old
    yield url
    admin.execute(f"DROP DATABASE {TEST_DB} WITH (FORCE)")
    admin.close()


@pytest.fixture(scope="module")
def conference(db_url):
    """One conference with an accepted chair and a stranger. Committed."""
    with psycopg.connect(db_url) as c:
        one = lambda sql, *p: c.execute(sql, p).fetchone()[0]
        chair = one("INSERT INTO core.person (full_name) VALUES ('Chair') RETURNING person_id")
        stranger = one("INSERT INTO core.person (full_name) VALUES ('Stranger') RETURNING person_id")
        conf = one("INSERT INTO core.conference (name, year, created_by) "
                   "VALUES ('Conf', 2027, %s) RETURNING conference_id", chair)
        c.execute("INSERT INTO core.conference_policy (conference_id, changed_by, k) "
                  "VALUES (%s, %s, 2)", (conf, chair))
        c.execute("INSERT INTO core.conference_member (conference_id, person_id, role, "
                  "invitation_status) VALUES (%s, %s, 'CHAIR', 'ACCEPTED')", (conf, chair))
        track = one("INSERT INTO core.track (conference_id, name) VALUES (%s, %s) "
                    "RETURNING track_id", conf, uuid.uuid4().hex[:8])
        c.execute("INSERT INTO core.track_deadline (track_id, deadline_type, due_at, changed_by) "
                  "VALUES (%s, 'SUBMISSION', now() + interval '1 day', %s)", (track, chair))
    return {"chair": chair, "stranger": stranger, "conference": conf, "track": track,
            "url": db_url}


def new_paper(conference, reviews=2, status="UNDER_REVIEW"):
    """A paper with two authors and `reviews` completed reviews in round 1. Committed."""
    with psycopg.connect(conference["url"]) as c:
        one = lambda sql, *p: c.execute(sql, p).fetchone()[0]
        first = one("INSERT INTO core.person (full_name) VALUES ('Author A') RETURNING person_id")
        second = one("INSERT INTO core.person (full_name) VALUES ('Author B') RETURNING person_id")
        sid = one("INSERT INTO core.submission (track_id, title, abstract, idempotency_key, "
                  "corresponding_author_id) VALUES (%s, 'Paper', 'Abstract', %s, %s) "
                  "RETURNING submission_id", conference["track"], uuid.uuid4(), first)
        c.execute("INSERT INTO core.authorship VALUES (%s, %s, 1, 50), (%s, %s, 2, 50)",
                  (sid, first, sid, second))
        c.execute("INSERT INTO core.submission_version (submission_id, version_no, file_path, "
                  "file_hash) VALUES (%s, 1, 'p.pdf', %s)", (sid, uuid.uuid4().hex * 2))
        for _ in range(reviews):
            reviewer = one("INSERT INTO core.person (full_name) VALUES ('Reviewer') "
                           "RETURNING person_id")
            c.execute(
                """
                INSERT INTO core.conference_member (
                    conference_id, person_id, role,
                    invitation_status, responded_at
                )
                VALUES (%s, %s, 'REVIEWER', 'ACCEPTED', NOW())
                """,
                (conference["conference"], reviewer)
            )
            assignment = one("INSERT INTO core.review_assignment (submission_id, reviewer_id, "
                             "assigned_by) VALUES (%s, %s, %s) RETURNING assignment_id",
                             sid, reviewer, conference["chair"])
            c.execute("INSERT INTO core.review (assignment_id, version_no, recommendation, "
                      "confidence) VALUES (%s, 1, 1, 4)", (assignment,))
        if status != "SUBMITTED":
            c.execute("UPDATE core.submission SET status = %s WHERE submission_id = %s",
                      (status, sid))
    return {"sid": sid, "authors": (first, second)}


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setattr(db, "URL", db_url)
    return TestClient(app)


def login(person):
    return {"Authorization": f"Bearer {make_token(person)}"}


def test_chair_decides_and_authors_are_notified(client, conference):
    paper = new_paper(conference)
    r = client.post(f"/submissions/{paper['sid']}/decisions", headers=login(conference["chair"]),
                    json={"type": "ACCEPTED"})
    assert r.status_code == 201, r.text
    assert r.json() == {"submission_id": paper["sid"], "round": 1, "decision": "ACCEPTED"}

    first = paper["authors"][0]
    mine = client.get("/me/notifications", headers=login(first)).json()
    assert [(n["type"], n["entity_type"], n["entity_id"]) for n in mine] == \
        [("DECISION", "Submission", paper["sid"])]


def test_non_chair_gets_403(client, conference):
    paper = new_paper(conference)
    r = client.post(f"/submissions/{paper['sid']}/decisions", headers=login(conference["stranger"]),
                    json={"type": "ACCEPTED"})
    assert r.status_code == 403
    assert "başkanı" in r.json()["detail"]


def test_fewer_than_k_reviews_need_a_justification(client, conference):
    paper = new_paper(conference, reviews=1)          # K = 2 in this conference
    url, auth = f"/submissions/{paper['sid']}/decisions", login(conference["chair"])
    r = client.post(url, headers=auth, json={"type": "REJECTED"})
    assert r.status_code == 422 and "gerekçe" in r.json()["detail"]
    r = client.post(url, headers=auth,
                    json={"type": "REJECTED", "justification": "One review only, deadline passed"})
    assert r.status_code == 201, r.text


def test_second_decision_in_the_same_round_gets_409(client, conference):
    paper = new_paper(conference)
    url, auth = f"/submissions/{paper['sid']}/decisions", login(conference["chair"])
    assert client.post(url, headers=auth, json={"type": "REVISION_REQUESTED"}).status_code == 201
    r = client.post(url, headers=auth, json={"type": "ACCEPTED"})
    assert r.status_code == 409


def test_paper_that_is_not_under_review_gets_409(client, conference):
    paper = new_paper(conference, status="SUBMITTED")
    r = client.post(f"/submissions/{paper['sid']}/decisions", headers=login(conference["chair"]),
                    json={"type": "ACCEPTED"})
    assert r.status_code == 409


def test_only_the_chair_can_start_a_review(client, conference):
    paper = new_paper(conference, reviews=0, status="SUBMITTED")
    auth = login(conference["chair"])
    assert client.post(f"/submissions/{paper['sid']}/start-review",
                       headers=login(conference["stranger"])).status_code == 403
    r = client.post(f"/submissions/{paper['sid']}/start-review", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "UNDER_REVIEW"


def test_audit_log_is_visible_to_the_chair_only(client, conference):
    paper = new_paper(conference)
    client.post(f"/submissions/{paper['sid']}/decisions", headers=login(conference["chair"]),
                json={"type": "ACCEPTED"})
    chair_view = client.get("/audit-log", headers=login(conference["chair"]),
                            params={"entity_type": "Submission", "entity_id": paper["sid"]})
    assert chair_view.status_code == 200
    assert [row["action"] for row in chair_view.json()] == ["DECISION_RECORDED"]
    stranger_view = client.get("/audit-log", headers=login(conference["stranger"]),
                               params={"entity_type": "Submission", "entity_id": paper["sid"]})
    assert stranger_view.json() == []


def test_every_t4_endpoint_needs_a_login(client, conference):
    paper = new_paper(conference)
    assert client.post(f"/submissions/{paper['sid']}/decisions",
                       json={"type": "ACCEPTED"}).status_code == 401
    assert client.get("/me/notifications").status_code == 401
    assert client.get("/audit-log").status_code == 401


def test_two_decisions_at_the_same_moment_only_one_wins(conference):
    """Two real connections decide the same paper together. The second waits for the
    row lock, then sees the first decision and is refused."""
    paper = new_paper(conference)
    barrier = threading.Barrier(2)

    def decide(kind):
        with psycopg.connect(conference["url"]) as c:
            barrier.wait()
            try:
                c.execute("SELECT core.fn_t4_record_decision(%s, %s, %s, NULL)",
                          (conference["chair"], paper["sid"], kind))
                return "ok"
            except psycopg.Error as e:
                return e.diag.constraint_name

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(decide, ["ACCEPTED", "REJECTED"]))
    assert sorted(results) == ["br22_one_decision_per_round", "ok"]
    with psycopg.connect(conference["url"]) as c:
        assert c.execute("SELECT count(*) FROM core.decision WHERE submission_id = %s",
                         (paper["sid"],)).fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM core.notification WHERE entity_id = %s",
                         (paper["sid"],)).fetchone()[0] == 2


def test_author_can_withdraw_a_revised_paper(client, conference):
    """BR-23 / Report 2.5: withdrawal is allowed until the final decision, REVISED included."""
    paper = new_paper(conference)
    with psycopg.connect(conference["url"]) as c:
        for status in ("REVISION_REQUESTED", "REVISED"):
            c.execute("UPDATE core.submission SET status = %s WHERE submission_id = %s",
                      (status, paper["sid"]))
    r = client.post(f"/submissions/{paper['sid']}/withdraw", headers=login(paper["authors"][0]))
    assert r.status_code == 200 and r.json()["status"] == "WITHDRAWN"


def test_t2_audit_visible_to_same_conference_chairs(
    client, conference
):
    cid = conference["conference"]
    tid = conference["track"]
    chair = conference["chair"]

    with psycopg.connect(conference["url"]) as c:

        def person(name):
            pid = c.execute(
                """
                INSERT INTO core.person (full_name)
                VALUES (%s)
                RETURNING person_id
                """,
                (name,)
            ).fetchone()[0]

            c.execute(
                """
                INSERT INTO core.person_email (
                    person_id, email, is_primary
                )
                VALUES (%s, %s, TRUE)
                """,
                (pid, uuid.uuid4().hex + "@test.edu")
            )

            return pid

        cochair = person("Second Chair")
        other_chair = person("Other Conference Chair")

        other_conf = c.execute(
            """
            INSERT INTO core.conference (
                name, year, created_by
            )
            VALUES ('Other Conference', 2027, %s)
            RETURNING conference_id
            """,
            (other_chair,)
        ).fetchone()[0]

        for conf, pid in [
            (cid, cochair),
            (other_conf, other_chair)
        ]:
            c.execute(
                """
                INSERT INTO core.conference_member (
                    conference_id, person_id, role,
                    invitation_status
                )
                VALUES (%s, %s, 'CHAIR', 'ACCEPTED')
                """,
                (conf, pid)
            )

        c.execute(
            """
            SELECT core.fn_t2_update_policy(
                %s, %s, 2, 6, 3, 1
            )
            """,
            (cid, chair)
        )

        c.execute(
            """
            SELECT core.fn_t2_set_deadline(
                %s, 'SUBMISSION',
                NOW() + INTERVAL '30 days',
                %s
            )
            """,
            (tid, chair)
        )

    for entity, entity_id, action in [
        ("Conference", cid, "POLICY_CHANGED"),
        ("Track", tid, "DEADLINE_EXTENDED")
    ]:
        params = {
            "entity_type": entity,
            "entity_id": entity_id
        }

        for actor in (chair, cochair):
            response = client.get(
                "/audit-log",
                headers=login(actor),
                params=params
            )

            assert response.status_code == 200

            assert action in [
                row["action"]
                for row in response.json()
            ]

        for actor in (
            other_chair,
            conference["stranger"]
        ):
            response = client.get(
                "/audit-log",
                headers=login(actor),
                params=params
            )

            assert response.status_code == 200
            assert response.json() == []
