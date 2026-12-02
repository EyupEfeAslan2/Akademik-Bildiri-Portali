"""T3 (Sidney): blind review — the reviewer's papers and the review form.

Every query runs as the database role app_reviewer, for the logged-in person
(SET LOCAL ROLE + app.person_id). So the database itself enforces blind review:
the reviewer sees only his own papers, never the authors (BR-18, BR-19), and a
score outside its range is refused (BR-20).
"""
import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import db
from .auth import current_person

router = APIRouter(tags=["T3 blind review"])

MESSAGES = {
    "br20_score_range": "Puan, ölçütün izin verilen aralığının dışında.",
    "review_recommendation_check": "Öneri -2 ile 2 arasında olmalı.",
    "review_confidence_check": "Güven 1 ile 5 arasında olmalı.",
}


def reviewer_conn(person_id: int):
    """A connection acting as this reviewer, with the reviewer's rights only."""
    conn = db.get_conn()
    conn.execute("SET LOCAL ROLE app_reviewer")
    conn.execute("SELECT set_config('app.person_id', %s, true)", (str(person_id),))
    return conn


def my_paper(conn, assignment_id: int):
    row = conn.execute(
        "SELECT assignment_id, round, submission_id, conference_id, title, abstract, track, "
        "version_no, can_review FROM core.v_t3_reviewer_papers WHERE assignment_id = %s",
        (assignment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Bu değerlendirme size atanmamış.")
    keys = ("assignment_id", "round", "submission_id", "conference_id", "title", "abstract",
            "track", "version_no", "can_review")
    return dict(zip(keys, row))


@router.get("/reviews/papers")
def my_papers(person_id: int = Depends(current_person)):
    """The papers assigned to me, without any author information (BR-18, BR-19)."""
    with reviewer_conn(person_id) as conn:
        rows = conn.execute(
            "SELECT p.assignment_id, p.round, p.title, p.track, p.version_no, r.submitted_at, p.can_review "
            "FROM core.v_t3_reviewer_papers p "
            "LEFT JOIN core.review r USING (assignment_id) "
            "ORDER BY r.submitted_at NULLS FIRST, p.assignment_id").fetchall()
    keys = ("assignment_id", "round", "title", "track", "version_no", "submitted_at", "can_review")
    return [dict(zip(keys, r)) for r in rows]


@router.get("/reviews/{assignment_id}")
def review_form(assignment_id: int, person_id: int = Depends(current_person)):
    """One paper, its criteria and my review so far (if any)."""
    with reviewer_conn(person_id) as conn:
        paper = my_paper(conn, assignment_id)
        criteria = conn.execute(
            "SELECT c.criterion_id, c.name, c.min_score, c.max_score, s.score "
            "FROM core.criterion c "
            "LEFT JOIN core.review_score s "
            "  ON s.criterion_id = c.criterion_id AND s.assignment_id = %s "
            "WHERE c.conference_id = %s ORDER BY c.criterion_id",
            (assignment_id, paper["conference_id"])).fetchall()
        review = conn.execute(
            "SELECT recommendation, confidence, submitted_at FROM core.review "
            "WHERE assignment_id = %s", (assignment_id,)).fetchone()
    keys = ("criterion_id", "name", "min_score", "max_score", "score")
    return {**paper,
            "criteria": [dict(zip(keys, c)) for c in criteria],
            "review": dict(zip(("recommendation", "confidence", "submitted_at"), review))
                      if review else None}


class Review(BaseModel):
    recommendation: int = Field(ge=-2, le=2)
    confidence: int = Field(ge=1, le=5)
    scores: dict[int, int]          # criterion_id -> score


@router.put("/reviews/{assignment_id}")
def save_review(assignment_id: int, body: Review, person_id: int = Depends(current_person)):
    """Saves (or changes) my review and its scores in one transaction.
    A late review is accepted; it is only flagged (BR-21)."""
    try:
        with reviewer_conn(person_id) as conn:
            conn.execute(
                "SELECT core.fn_t3_lock_review(%s)",
                (assignment_id,)
            )

            paper = my_paper(conn, assignment_id)

            if not paper["can_review"]:
                raise HTTPException(
                    409,
                    "Bu değerlendirme turu aktif değil."
                )

            needed = {r[0] for r in conn.execute(
                "SELECT criterion_id FROM core.criterion WHERE conference_id = %s",
                (paper["conference_id"],))}
            if set(body.scores) != needed:
                raise HTTPException(422, "Her ölçüt için bir puan verilmeli.")
            conn.execute(
                "INSERT INTO core.review (assignment_id, version_no, recommendation, confidence) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (assignment_id) DO UPDATE SET "
                "recommendation = EXCLUDED.recommendation, confidence = EXCLUDED.confidence",
                (assignment_id, paper["version_no"], body.recommendation, body.confidence))
            for criterion_id, score in body.scores.items():
                conn.execute(
                    "INSERT INTO core.review_score (assignment_id, criterion_id, score) "
                    "VALUES (%s, %s, %s) ON CONFLICT (assignment_id, criterion_id) "
                    "DO UPDATE SET score = EXCLUDED.score",
                    (assignment_id, criterion_id, score))
    except psycopg.errors.IntegrityError as e:
        raise HTTPException(409, MESSAGES.get(e.diag.constraint_name,
                                              e.diag.message_primary)) from e
    return {"saved": True}

from fastapi.responses import FileResponse
from . import files


@router.get("/reviews/{assignment_id}/file")
def review_pdf(
    assignment_id: int,
    person_id: int = Depends(current_person)
):
    with reviewer_conn(person_id) as conn:
        paper = my_paper(conn, assignment_id)

        row = conn.execute(
            "SELECT core.fn_t3_review_file(%s)",
            (assignment_id,)
        ).fetchone()

    if not row or not row[0]:
        raise HTTPException(404, "Dosya bulunamadı.")

    root = files.storage_dir().resolve()
    path = (root / row[0]).resolve()

    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "Dosya bulunamadı.")

    return FileResponse(
        path,
        media_type="application/pdf",
        filename=(
            f"bildiri-v{paper['version_no']}.pdf"
        ),
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, no-store"
        }
    )
