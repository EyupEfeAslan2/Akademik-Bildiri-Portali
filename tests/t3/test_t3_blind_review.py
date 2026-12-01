"""BR-18 and BR-19: blind review, checked with the database roles."""
import psycopg
import pytest


def act_as(conn, role, person):
    """From here on, this test runs as `role`, logged in as `person`."""
    conn.execute(f"SET LOCAL ROLE {role}")
    conn.execute("SELECT set_config('app.person_id', %s, true)", (str(person),))


def papers(conn):
    return conn.execute("SELECT * FROM core.v_t3_reviewer_papers")


def test_reviewer_sees_assigned_paper(conn, review):
    """BR-19: the reviewer sees the paper assigned to him"""
    act_as(conn, "app_reviewer", review["reviewer"])
    rows = papers(conn).fetchall()
    assert [r[2] for r in rows] == [review["paper"]]


def test_other_reviewer_sees_nothing(conn, review):
    """BR-19: another reviewer does not see that paper"""
    other = conn.execute("INSERT INTO core.person (full_name) VALUES ('Other') "
                         "RETURNING person_id").fetchone()[0]
    act_as(conn, "app_reviewer", other)
    assert papers(conn).fetchall() == []


def test_reviewer_view_has_no_author_columns(conn, review):
    """BR-18: the reviewer's view has no author or person columns"""
    act_as(conn, "app_reviewer", review["reviewer"])
    columns = [c.name for c in papers(conn).description]
    assert not any(word in c for c in columns for word in ("author", "person", "name", "email"))


@pytest.mark.parametrize("table", ["person", "person_email", "authorship"])
def test_reviewer_cannot_read_author_data(conn, review, table):
    """BR-18: the reviewer cannot read person, person_email or authorship"""
    act_as(conn, "app_reviewer", review["reviewer"])
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"SELECT * FROM core.{table}")


@pytest.mark.parametrize("table", ["review_assignment", "review", "review_score"])
def test_author_cannot_see_reviewers(conn, review, table):
    """BR-18: the author cannot read assignments, reviews or scores"""
    act_as(conn, "app_author", review["author"])
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"SELECT * FROM core.{table}")


def test_reviewer_writes_own_review(conn, review):
    """BR-19: the reviewer can write the review and scores of his own assignment"""
    conn.execute("DELETE FROM core.review WHERE assignment_id = %s", (review["assignment"],))
    act_as(conn, "app_reviewer", review["reviewer"])
    conn.execute("INSERT INTO core.review (assignment_id, version_no, recommendation, confidence) "
                 "VALUES (%s, 1, 1, 3)", (review["assignment"],))
    conn.execute("INSERT INTO core.review_score (assignment_id, criterion_id, score) "
                 "VALUES (%s, %s, 4)", (review["assignment"], review["criterion"]))
    assert conn.execute("SELECT count(*) FROM core.review_score").fetchone()[0] == 1


def test_reviewer_cannot_write_someone_elses_review(conn, review):
    """BR-19: another reviewer cannot write a review for that assignment"""
    conn.execute("DELETE FROM core.review WHERE assignment_id = %s", (review["assignment"],))
    other = conn.execute("INSERT INTO core.person (full_name) VALUES ('Other') "
                         "RETURNING person_id").fetchone()[0]
    act_as(conn, "app_reviewer", other)
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        conn.execute("INSERT INTO core.review (assignment_id, version_no, recommendation, "
                     "confidence) VALUES (%s, 1, 1, 3)", (review["assignment"],))


def test_reviewer_cannot_read_other_reviews(conn, review):
    """BR-19: another reviewer reads 0 reviews (the existing one is hidden)"""
    other = conn.execute("INSERT INTO core.person (full_name) VALUES ('Other') "
                         "RETURNING person_id").fetchone()[0]
    act_as(conn, "app_reviewer", other)
    assert conn.execute("SELECT count(*) FROM core.review").fetchone()[0] == 0