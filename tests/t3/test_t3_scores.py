"""BR-20: a score must be within its criterion's range (here 1 to 5)."""
import psycopg
import pytest

SCORE = "INSERT INTO core.review_score (assignment_id, criterion_id, score) VALUES (%s, %s, %s)"


@pytest.mark.parametrize("score", [0, 6, -1])
def test_score_outside_range_refused(conn, review, score):
    """BR-20: scores 0, 6 and -1 are refused for a 1-5 criterion"""
    with pytest.raises(psycopg.errors.CheckViolation, match="outside 1 to 5"):
        conn.execute(SCORE, (review["assignment"], review["criterion"], score))


@pytest.mark.parametrize("score", [1, 3, 5])
def test_score_inside_range_accepted(conn, review, score):
    """BR-20: scores 1, 3 and 5 (limits included) are accepted"""
    conn.execute(SCORE, (review["assignment"], review["criterion"], score))
    saved = conn.execute("SELECT score FROM core.review_score WHERE assignment_id = %s",
                         (review["assignment"],)).fetchone()[0]
    assert saved == score


def test_changing_a_score_to_outside_refused(conn, review):
    """BR-20: an UPDATE to 9 is refused too"""
    conn.execute(SCORE, (review["assignment"], review["criterion"], 4))
    with pytest.raises(psycopg.errors.CheckViolation, match="outside 1 to 5"):
        conn.execute("UPDATE core.review_score SET score = 9 WHERE assignment_id = %s",
                     (review["assignment"],))