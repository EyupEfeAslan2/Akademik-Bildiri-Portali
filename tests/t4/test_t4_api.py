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


def create_email_invitation(client, conference):
    email = uuid.uuid4().hex + "@test.edu"

    response = client.post(
        f"/t2/conferences/{conference['conference']}"
        "/invitations/by-email",
        headers=login(conference["chair"]),
        json={
            "full_name": "Invited Academic",
            "email": email,
            "role": "REVIEWER"
        }
    )

    assert response.status_code == 201, response.text
    assert response.json()["account_created"] is True
    assert response.json()["activation_required"] is True

    return email, response.json()


def activation_data(conference, email, invitation):
    return {
        "conference_id": conference["conference"],
        "email": email,
        "token": invitation["invitation_token"],
        "password": "Example-Test-Password-123",
        "accept": True
    }


def test_email_invitation_and_activation(client, conference):
    email, invitation = create_email_invitation(
        client, conference
    )

    data = activation_data(
        conference, email, invitation
    )

    # Inactive accounts cannot log in.
    response = client.post(
        "/auth/login",
        json={
            "email": email,
            "password": data["password"]
        }
    )
    assert response.status_code == 401

    response = client.post(
        "/t2/invitations/activate",
        json=data
    )

    assert response.status_code == 200, response.text

    result = response.json()
    assert result["person_id"] == invitation["person_id"]
    assert result["invitation_status"] == "ACCEPTED"

    response = client.get(
        "/me",
        headers={
            "Authorization": "Bearer " + result["token"]
        }
    )

    assert response.status_code == 200
    assert response.json()["person_id"] == result["person_id"]

    response = client.post(
        "/auth/login",
        json={
            "email": email,
            "password": data["password"]
        }
    )

    assert response.status_code == 200

    # Reusing the invitation must fail.
    response = client.post(
        "/t2/invitations/activate",
        json=data
    )
    assert response.status_code == 400


def test_activation_wrong_token_or_email(client, conference):
    email, invitation = create_email_invitation(
        client, conference
    )

    data = activation_data(conference, email, invitation)

    for wrong in [
        {"token": "invalid-token"},
        {"email": "wrong@test.edu"},
        {"conference_id": 999999999}
    ]:
        response = client.post(
            "/t2/invitations/activate",
            json={**data, **wrong}
        )

        assert response.status_code == 400

    # Failed attempts must not activate or consume the account.
    response = client.post(
        "/t2/invitations/activate",
        json=data
    )
    assert response.status_code == 200


def test_expired_email_invitation(client, conference):
    email, invitation = create_email_invitation(
        client, conference
    )

    with psycopg.connect(conference["url"]) as c:
        c.execute(
            """
            UPDATE core.conference_member
            SET token_expires_at =
                clock_timestamp() - INTERVAL '1 minute'
            WHERE conference_id = %s
              AND person_id = %s
            """,
            (
                conference["conference"],
                invitation["person_id"]
            )
        )

    response = client.post(
        "/t2/invitations/activate",
        json=activation_data(conference, email, invitation)
    )

    assert response.status_code == 400

    with psycopg.connect(conference["url"]) as c:
        row = c.execute(
            """
            SELECT password_hash
            FROM core.person
            WHERE person_id = %s
            """,
            (invitation["person_id"],)
        ).fetchone()

        assert row[0] is None


def test_existing_account_password_cannot_be_replaced(
    client, conference
):
    email = uuid.uuid4().hex + "@test.edu"
    password = "Original-Test-Password-123"

    registered = client.post(
        "/auth/register",
        json={
            "full_name": "Existing Academic",
            "email": email,
            "password": password
        }
    )

    assert registered.status_code == 201

    response = client.post(
        f"/t2/conferences/{conference['conference']}"
        "/invitations/by-email",
        headers=login(conference["chair"]),
        json={
            "full_name": "Existing Academic",
            "email": email.upper()
        }
    )

    assert response.status_code == 201, response.text

    invitation = response.json()

    assert invitation["person_id"] == registered.json()["person_id"]
    assert invitation["account_created"] is False
    assert invitation["activation_required"] is False

    response = client.post(
        "/t2/invitations/activate",
        json=activation_data(conference, email, invitation)
    )

    assert response.status_code == 409

    # The original password and normal invitation flow remain valid.
    logged_in = client.post(
        "/auth/login",
        json={"email": email, "password": password}
    )

    assert logged_in.status_code == 200

    response = client.post(
        "/t2/invitations/respond",
        headers={
            "Authorization": "Bearer " + logged_in.json()["token"]
        },
        json={
            "conference_id": conference["conference"],
            "token": invitation["invitation_token"],
            "accept": True
        }
    )

    assert response.status_code == 200
    assert response.json()["invitation_status"] == "ACCEPTED"


def test_non_chair_cannot_create_invited_account(
    client, conference
):
    email = uuid.uuid4().hex + "@test.edu"

    response = client.post(
        f"/t2/conferences/{conference['conference']}"
        "/invitations/by-email",
        headers=login(conference["stranger"]),
        json={
            "full_name": "Unauthorized Invitation",
            "email": email
        }
    )

    assert response.status_code == 403

    with psycopg.connect(conference["url"]) as c:
        assert c.execute(
            "SELECT count(*) FROM core.person_email WHERE email = %s",
            (email,)
        ).fetchone()[0] == 0


def test_decline_during_activation(client, conference):
    email, invitation = create_email_invitation(
        client, conference
    )

    data = activation_data(conference, email, invitation)
    data["accept"] = False

    response = client.post(
        "/t2/invitations/activate",
        json=data
    )

    assert response.status_code == 200
    assert response.json()["invitation_status"] == "DECLINED"


def test_concurrent_invitation_activation(client, conference):
    email, invitation = create_email_invitation(
        client, conference
    )

    data = activation_data(conference, email, invitation)
    barrier = threading.Barrier(2)

    passwords = [
        "Concurrent-Test-Password-A",
        "Concurrent-Test-Password-B"
    ]

    def activate(password):
        barrier.wait(timeout=10)

        with TestClient(app) as local_client:
            response = local_client.post(
                "/t2/invitations/activate",
                json={**data, "password": password}
            )

        return response.status_code, password

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(activate, passwords))

    assert sorted(code for code, _ in results) == [200, 400]

    for code, password in results:
        response = client.post(
            "/auth/login",
            json={"email": email, "password": password}
        )

        assert response.status_code == (
            200 if code == 200 else 401
        )

    with psycopg.connect(conference["url"]) as c:
        row = c.execute(
            """
            SELECT invitation_status, invite_token_hash
            FROM core.conference_member
            WHERE conference_id = %s
              AND person_id = %s
            """,
            (
                conference["conference"],
                invitation["person_id"]
            )
        ).fetchone()

        assert row == ("ACCEPTED", None)


def test_chair_review_summary(client, conference):
    paper = new_paper(conference, reviews=2)

    response = client.get(
        f"/submissions/{paper['sid']}/review-summary",
        headers=login(conference["chair"])
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["paper"]["required_reviews"] == 2
    assert data["paper"]["current_round"] == 1

    summary = data["rounds"][0]

    assert summary["assigned_count"] == 2
    assert summary["completed_count"] == 2
    assert float(
        summary["average_recommendation"]
    ) == 1.0

    assert summary["weak_accept"] == 2
    assert summary["disagreement"] is False


def test_review_summary_is_private(client, conference):
    paper = new_paper(conference)

    url = (
        f"/submissions/{paper['sid']}/review-summary"
    )

    for person in (
        conference["stranger"],
        *paper["authors"]
    ):
        response = client.get(
            url, headers=login(person)
        )

        assert response.status_code == 404

    assert client.get(url).status_code == 401


def test_review_summary_disagreement(client, conference):
    paper = new_paper(conference, reviews=2)

    with psycopg.connect(conference["url"]) as c:

        assignments = c.execute(
            """
            SELECT assignment_id
            FROM core.review_assignment
            WHERE submission_id = %s
            ORDER BY assignment_id
            """,
            (paper["sid"],)
        ).fetchall()

        for (aid,), recommendation in zip(
            assignments, [-2, 2]
        ):
            c.execute(
                """
                UPDATE core.review
                SET recommendation = %s
                WHERE assignment_id = %s
                """,
                (recommendation, aid)
            )

    response = client.get(
        f"/submissions/{paper['sid']}/review-summary",
        headers=login(conference["chair"])
    )

    assert response.status_code == 200, response.text

    summary = response.json()["rounds"][0]

    assert summary["disagreement"] is True
    assert summary["recommendation_spread"] == 4
    assert summary["strong_accept"] == 1
    assert summary["strong_reject"] == 1
    assert float(
        summary["average_recommendation"]
    ) == 0.0


def test_conflicted_chair_cannot_read_summary(
    client, conference
):
    paper = new_paper(conference)

    with psycopg.connect(conference["url"]) as c:
        c.execute(
            """
            INSERT INTO core.declared_conflict (
                person_a, person_b, reason
            )
            VALUES (%s, %s, 'Test conflict')
            """,
            (
                conference["chair"],
                paper["authors"][0]
            )
        )

    response = client.get(
        f"/submissions/{paper['sid']}/review-summary",
        headers=login(conference["chair"])
    )

    assert response.status_code == 403


def test_author_history_and_acceptance_letter(client, conference):
    paper = new_paper(conference)
    sid = paper["sid"]
    path = f"/submissions/{sid}"

    for author in paper["authors"]:
        auth = login(author)

        history = client.get(
            path + "/decision-history", headers=auth
        )
        assert history.status_code == 200
        assert history.json() == []

        letter = client.get(
            path + "/acceptance-letter", headers=auth
        )
        assert letter.status_code == 409

    decision = client.post(
        path + "/decisions",
        headers=login(conference["chair"]),
        json={"type": "ACCEPTED"}
    )

    assert decision.status_code == 201, decision.text

    for author in paper["authors"]:
        auth = login(author)

        history = client.get(
            path + "/decision-history", headers=auth
        )

        assert history.status_code == 200
        assert history.json()[0]["decision"] == "ACCEPTED"
        assert history.json()[0]["round"] == 1
        assert "reviewer_id" not in history.json()[0]

        letter = client.get(
            path + "/acceptance-letter", headers=auth
        )

        assert letter.status_code == 200
        assert "Bildiri Kabul Mektubu" in letter.text
        assert "Author A" in letter.text
        assert "Author B" in letter.text
        assert "no-store" in letter.headers["cache-control"]


def test_author_documents_are_private(client, conference):
    paper = new_paper(conference)
    path = f"/submissions/{paper['sid']}"

    for endpoint in (
        "/decision-history",
        "/acceptance-letter"
    ):
        assert client.get(path + endpoint).status_code == 401

        for person in (
            conference["stranger"],
            conference["chair"]
        ):
            response = client.get(
                path + endpoint,
                headers=login(person)
            )

            assert response.status_code == 404


def test_conference_report_permissions(client, conference):
    cid = conference["conference"]
    path = f"/t2/conferences/{cid}/reports"

    for name in (
        "late-reviews",
        "disagreement",
        "acceptance-rate"
    ):
        url = f"{path}/{name}"

        assert client.get(url).status_code == 401

        response = client.get(
            url,
            headers=login(conference["stranger"])
        )
        assert response.status_code == 403

        response = client.get(
            url,
            headers=login(conference["chair"])
        )
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), list)


def test_conference_acceptance_rate(client, conference):
    paper = new_paper(conference)
    sid = paper["sid"]
    auth = login(conference["chair"])

    response = client.post(
        f"/submissions/{sid}/decisions",
        headers=auth,
        json={"type": "ACCEPTED"}
    )
    assert response.status_code == 201

    cid = conference["conference"]

    response = client.get(
        f"/t2/conferences/{cid}/reports/acceptance-rate",
        headers=auth
    )

    assert response.status_code == 200

    rows = response.json()
    track = conference["track"]

    assert all(row["track_id"] == track for row in rows)
    assert rows[0]["accepted"] >= 1
