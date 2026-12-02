"""The T3 screens' backend: the reviewer's paper list and review form.
Runs on its own temporary database, because the API really commits."""
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

import manage
from backend.app import db
from backend.app.auth import make_token
from backend.app.main import app
from tests.conftest import URL

TEST_DB = "portal_t3_test"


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


@pytest.fixture
def world(db_url):
    """A conference with two criteria (1-5), one paper, and two reviewers;
    only the first is assigned. Committed, because the API reads it."""
    with psycopg.connect(db_url) as c:
        one = lambda sql, *p: c.execute(sql, p).fetchone()[0]
        person = lambda name: one("INSERT INTO core.person (full_name) VALUES (%s) "
                                  "RETURNING person_id", name)
        chair, author, reviewer, other = (person(n) for n in
                                          ("Chair", "Secret Author", "Reviewer", "Other"))
        conf = one("INSERT INTO core.conference (name, year, created_by) "
                   "VALUES ('Conf', 2027, %s) RETURNING conference_id", chair)
        c.execute("INSERT INTO core.conference_policy (conference_id, changed_by) VALUES (%s, %s)",
                  (conf, chair))
        criteria = [one("INSERT INTO core.criterion (conference_id, name, min_score, max_score) "
                        "VALUES (%s, %s, 1, 5) RETURNING criterion_id", conf, n)
                    for n in ("Originality", "Writing")]
        track = one("INSERT INTO core.track (conference_id, name) VALUES (%s, %s) "
                    "RETURNING track_id", conf, uuid.uuid4().hex[:8])
        c.execute("INSERT INTO core.track_deadline (track_id, deadline_type, due_at, changed_by) "
                  "VALUES (%s, 'SUBMISSION', now() + interval '1 day', %s)", (track, chair))
        paper = one("INSERT INTO core.submission (track_id, title, abstract, idempotency_key, "
                    "corresponding_author_id) VALUES (%s, 'Blind Paper', 'Abstract', %s, %s) "
                    "RETURNING submission_id", track, uuid.uuid4(), author)
        c.execute("INSERT INTO core.authorship VALUES (%s, %s, 1, 100)", (paper, author))
        c.execute("INSERT INTO core.submission_version (submission_id, version_no, file_path, "
                  "file_hash) VALUES (%s, 1, 'p.pdf', %s)", (paper, uuid.uuid4().hex * 2))
        # Valid memberships required by T2 assignment rules.
        c.execute(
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

        c.execute(
            "UPDATE core.submission SET status = 'UNDER_REVIEW' WHERE submission_id = %s",
            (paper,)
        )
        assignment = one("INSERT INTO core.review_assignment (submission_id, reviewer_id, "
                         "assigned_by) VALUES (%s, %s, %s) RETURNING assignment_id",
                         paper, reviewer, chair)
    return {"reviewer": reviewer, "other": other, "author": author, "criteria": criteria,
            "assignment": assignment}


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setattr(db, "URL", db_url)
    return TestClient(app)


def login(person):
    return {"Authorization": f"Bearer {make_token(person)}"}


def review(world, scores=(4, 3), recommendation=1):
    return {"recommendation": recommendation, "confidence": 4,
            "scores": dict(zip(map(str, world["criteria"]), scores))}


def test_login_required(client):
    """BR-19: without logging in, no paper list"""
    assert client.get("/reviews/papers").status_code == 401


def test_reviewer_sees_his_paper_without_authors(client, world):
    """BR-18, BR-19: the list shows the assigned paper, and no author name anywhere"""
    r = client.get("/reviews/papers", headers=login(world["reviewer"]))
    assert r.status_code == 200
    mine = [p for p in r.json() if p["assignment_id"] == world["assignment"]]
    assert len(mine) == 1 and mine[0]["title"] == "Blind Paper"
    form = client.get(f"/reviews/{world['assignment']}", headers=login(world["reviewer"]))
    assert "Secret Author" not in r.text + form.text


def test_other_reviewer_gets_nothing(client, world):
    """BR-19: another reviewer neither lists nor opens the paper"""
    r = client.get("/reviews/papers", headers=login(world["other"]))
    assert all(p["assignment_id"] != world["assignment"] for p in r.json())
    assert client.get(f"/reviews/{world['assignment']}",
                      headers=login(world["other"])).status_code == 404
    assert client.put(f"/reviews/{world['assignment']}", json=review(world),
                      headers=login(world["other"])).status_code == 404


def test_form_lists_the_criteria(client, world):
    """The form shows both criteria with their 1-5 range"""
    form = client.get(f"/reviews/{world['assignment']}", headers=login(world["reviewer"])).json()
    assert [(c["name"], c["min_score"], c["max_score"]) for c in form["criteria"]] == \
           [("Originality", 1, 5), ("Writing", 1, 5)]
    assert form["review"] is None


def test_save_and_change_review(client, world):
    """The reviewer saves a review, then changes it; the form shows the new scores"""
    url, me = f"/reviews/{world['assignment']}", login(world["reviewer"])
    assert client.put(url, json=review(world, (4, 3)), headers=me).status_code == 200
    assert client.put(url, json=review(world, (5, 2), -1), headers=me).status_code == 200
    form = client.get(url, headers=me).json()
    assert [c["score"] for c in form["criteria"]] == [5, 2]
    assert form["review"]["recommendation"] == -1


def test_score_outside_range_refused(client, world):
    """BR-20: a score of 6 is refused with a clear message, and nothing is saved"""
    url, me = f"/reviews/{world['assignment']}", login(world["reviewer"])
    r = client.put(url, json=review(world, (6, 3)), headers=me)
    assert r.status_code == 409 and "aralığının dışında" in r.json()["detail"]
    assert client.get(url, headers=me).json()["review"] is None


def test_missing_score_refused(client, world):
    """Every criterion needs a score"""
    body = review(world)
    body["scores"].popitem()
    r = client.put(f"/reviews/{world['assignment']}", json=body, headers=login(world["reviewer"]))
    assert r.status_code == 422

def test_review_lifecycle_across_revision(
    client, world, db_url
):
    aid1 = world["assignment"]
    reviewer = world["reviewer"]
    auth = login(reviewer)

    with psycopg.connect(db_url) as c:
        sid, chair, tid = c.execute(
            """
            SELECT
                a.submission_id,
                a.assigned_by,
                s.track_id
            FROM core.review_assignment a
            JOIN core.submission s
              ON s.submission_id = a.submission_id
            WHERE a.assignment_id = %s
            """,
            (aid1,)
        ).fetchone()

        c.execute(
            """
            INSERT INTO core.track_deadline (
                track_id, deadline_type,
                due_at, changed_by
            )
            VALUES (
                %s, 'REVISION',
                NOW() + INTERVAL '1 day', %s
            )
            """,
            (tid, chair)
        )

    url1 = f"/reviews/{aid1}"

    # Round 1 uses version 1.
    form = client.get(url1, headers=auth).json()

    assert form["version_no"] == 1
    assert form["can_review"] is True

    response = client.put(
        url1,
        headers=auth,
        json=review(world, (4, 3))
    )
    assert response.status_code == 200, response.text

    # Chair requests revision.
    response = client.post(
        f"/submissions/{sid}/decisions",
        headers=login(chair),
        json={
            "type": "REVISION_REQUESTED",
            "justification": "Revision required; one review available"
        }
    )
    assert response.status_code == 201, response.text

    assert client.get(
        url1, headers=auth
    ).json()["can_review"] is False

    # Register the revised version using T1's database rules.
    with psycopg.connect(db_url) as c:
        c.execute(
            """
            INSERT INTO core.submission_version (
                submission_id, version_no,
                file_path, file_hash
            )
            VALUES (%s, 2, 'revised.pdf', %s)
            """,
            (sid, uuid.uuid4().hex * 2)
        )

        c.execute(
            """
            UPDATE core.submission
            SET status = 'REVISED'
            WHERE submission_id = %s
            """,
            (sid,)
        )

    response = client.post(
        f"/submissions/{sid}/start-review",
        headers=login(chair)
    )
    assert response.status_code == 200, response.text

    with psycopg.connect(db_url) as c:
        aid2 = c.execute(
            """
            SELECT assignment_id
            FROM core.review_assignment
            WHERE submission_id = %s
              AND reviewer_id = %s
              AND round = 2
            """,
            (sid, reviewer)
        ).fetchone()[0]

    assert aid2 != aid1

    url2 = f"/reviews/{aid2}"

    old = client.get(url1, headers=auth).json()
    new = client.get(url2, headers=auth).json()

    assert old["round"] == 1
    assert old["version_no"] == 1
    assert old["can_review"] is False

    assert new["round"] == 2
    assert new["version_no"] == 2
    assert new["can_review"] is True

    # The old review cannot be modified.
    response = client.put(
        url1,
        headers=auth,
        json=review(world, (1, 1))
    )
    assert response.status_code == 409

    # The new review is writable.
    response = client.put(
        url2,
        headers=auth,
        json=review(world, (5, 4))
    )
    assert response.status_code == 200, response.text

    # Final decision closes round 2.
    response = client.post(
        f"/submissions/{sid}/decisions",
        headers=login(chair),
        json={
            "type": "ACCEPTED",
            "justification": "Final decision based on available review"
        }
    )
    assert response.status_code == 201, response.text

    assert client.get(
        url2, headers=auth
    ).json()["can_review"] is False

    assert client.put(
        url2,
        headers=auth,
        json=review(world, (2, 2))
    ).status_code == 409

    # Both reviews retain their correct versions.
    with psycopg.connect(db_url) as c:
        rows = c.execute(
            """
            SELECT a.round, r.version_no
            FROM core.review r
            JOIN core.review_assignment a
              ON a.assignment_id = r.assignment_id
            WHERE a.submission_id = %s
            ORDER BY a.round
            """,
            (sid,)
        ).fetchall()

        assert rows == [(1, 1), (2, 2)]

        # Check direct writes under the reviewer role.
        c.execute("SET LOCAL ROLE app_reviewer")

        c.execute(
            "SELECT set_config('app.person_id', %s, true)",
            (str(reviewer),)
        )

        result = c.execute(
            """
            UPDATE core.review
            SET recommendation = -2
            WHERE assignment_id = %s
            """,
            (aid1,)
        )

        assert result.rowcount == 0


def test_reviewer_pdf_access(
    client, world, monkeypatch, tmp_path
):
    from backend.app import files

    monkeypatch.setattr(
        files, "storage_dir", lambda: tmp_path
    )

    content = b"%PDF-1.4\nTest PDF content\n%%EOF"

    (tmp_path / "p.pdf").write_bytes(content)

    url = f"/reviews/{world['assignment']}/file"

    response = client.get(
        url,
        headers=login(world["reviewer"])
    )

    assert response.status_code == 200, response.text
    assert response.content == content
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"

    # Outsiders and authors cannot use the reviewer endpoint.
    for actor in (world["other"], world["author"]):
        response = client.get(url, headers=login(actor))
        assert response.status_code == 404

    assert client.get(url).status_code == 401


def test_nonexistent_review_version_refused(
    world, db_url
):
    with psycopg.connect(db_url) as c:
        with pytest.raises(
            psycopg.errors.CheckViolation
        ) as error:
            with c.transaction():
                c.execute(
                    """
                    INSERT INTO core.review (
                        assignment_id,
                        version_no,
                        recommendation,
                        confidence
                    )
                    VALUES (%s, 999, 1, 4)
                    """,
                    (world["assignment"],)
                )

        assert error.value.diag.constraint_name == \
            "br28_review_version_exists"


def test_review_version_is_immutable(
    client, world, db_url
):
    aid = world["assignment"]

    response = client.put(
        f"/reviews/{aid}",
        headers=login(world["reviewer"]),
        json=review(world)
    )

    assert response.status_code == 200, response.text

    with psycopg.connect(db_url) as c:
        with pytest.raises(
            psycopg.errors.CheckViolation
        ) as error:
            with c.transaction():
                c.execute(
                    """
                    UPDATE core.review
                    SET version_no = 2
                    WHERE assignment_id = %s
                    """,
                    (aid,)
                )

        assert error.value.diag.constraint_name == \
            "br28_review_version_immutable"

        assert c.execute(
            """
            SELECT version_no
            FROM core.review
            WHERE assignment_id = %s
            """,
            (aid,)
        ).fetchone()[0] == 1
