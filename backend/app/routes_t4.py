"""T4 (Selim): decisions, notifications and the audit log.

The rules live in the database (db/migrations/*_t4_*.sql). Each request runs
its decision in one transaction; a refusal by the database becomes an HTTP error.
"""
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import db
from .auth import current_person

router = APIRouter(tags=["T4 decisions and audit"])

# database constraint -> (HTTP status, Turkish message shown to the user)
MESSAGES = {
    "br22_submission_exists": (404, "Böyle bir bildiri yok."),
    "br22_chair_only": (403, "Yalnızca bu konferansın kabul edilmiş başkanı karar verebilir."),
    "br24_conflict_of_interest": (403, "Çıkar çatışması nedeniyle bu bildiriye karar veremezsiniz."),
    "br22_decision_type": (422, "Karar türü geçersiz."),
    "br22_policy_missing": (409, "Konferans için bir değerlendirme politikası tanımlı değil."),
    "br22_one_decision_per_round": (409, "Bu değerlendirme turu için zaten karar verilmiş."),
    "br23_decision_status": (409, "Yalnızca değerlendirmedeki bildiriler karara bağlanabilir."),
    "br23_status_transition": (409, "Bildirinin durumu bu geçişe izin vermiyor."),
    "br26_revision_limit": (409, "Bu bildiri için revizyon hakkı kalmadı."),
    "br22_reviews_below_k": (422, "Tamamlanan değerlendirme sayısı yetersiz; gerekçe yazın."),
    "br25_audit_append_only": (409, "Denetim kaydı değiştirilemez."),
}


def t4_error(e: psycopg.Error) -> HTTPException:
    """A refusal by the database becomes a readable HTTP error (403, 404, 409, 422)."""
    name = e.diag.constraint_name
    if name in MESSAGES:
        code, message = MESSAGES[name]
        return HTTPException(code, message)
    if e.sqlstate == "42501":
        return HTTPException(403, e.diag.message_primary)
    if e.sqlstate in ("23505", "23514", "P0001"):
        return HTTPException(409, e.diag.message_primary)
    return HTTPException(500, "Veritabanı hatası.")


# ---- decisions -----------------------------------------------------------
class DecisionIn(BaseModel):
    type: Literal["ACCEPTED", "REJECTED", "REVISION_REQUESTED"]
    justification: str | None = Field(default=None, max_length=5000)


def set_actor(conn, person_id: int):
    """Tells the database who is acting (used by the audit records)."""
    conn.execute("SELECT set_config('app.person_id', %s, true)", (str(person_id),))


@router.post("/submissions/{submission_id}/decisions", status_code=201)
def record_decision(submission_id: int, body: DecisionIn,
                    person_id: int = Depends(current_person)):
    """The chair's decision. One transaction: decision, status, notifications, audit."""
    try:
        with db.get_conn() as conn:
            set_actor(conn, person_id)
            review_round = conn.execute(
                "SELECT core.fn_t4_record_decision(%s, %s, %s, %s)",
                (person_id, submission_id, body.type, body.justification)).fetchone()[0]
    except psycopg.Error as e:
        raise t4_error(e) from e
    return {"submission_id": submission_id, "round": review_round, "decision": body.type}


@router.post("/submissions/{submission_id}/start-review")
def start_review(submission_id: int, person_id: int = Depends(current_person)):
    """The chair starts a review round (SUBMITTED or REVISED -> UNDER_REVIEW)."""
    try:
        with db.get_conn() as conn:
            set_actor(conn, person_id)
            conn.execute("SELECT core.fn_t4_start_review(%s, %s)", (person_id, submission_id))
    except psycopg.Error as e:
        raise t4_error(e) from e
    return {"submission_id": submission_id, "status": "UNDER_REVIEW"}


# ---- notifications -------------------------------------------------------
@router.get("/me/notifications")
def my_notifications(limit: int = Query(50, ge=1, le=200),
                     person_id: int = Depends(current_person)):
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT notification_id, type, entity_type, entity_id, created_at "
            "FROM core.notification WHERE person_id = %s "
            "ORDER BY created_at DESC, notification_id DESC LIMIT %s",
            (person_id, limit)).fetchall()
    keys = ("notification_id", "type", "entity_type", "entity_id", "created_at")
    return [dict(zip(keys, r)) for r in rows]


# ---- audit log -----------------------------------------------------------
@router.get("/audit-log")
def audit_log(entity_type: str | None = None, entity_id: int | None = None,
              limit: int = Query(100, ge=1, le=500),
              person_id: int = Depends(current_person)):
    """Records the caller did themselves, plus records about submissions of
    conferences where the caller is an accepted chair."""
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT l.log_id, l.actor_id, l.action, l.entity_type, l.entity_id,
                   l.old_value, l.new_value, l.created_at
            FROM core.audit_log l
            WHERE (%(entity_type)s::text IS NULL OR l.entity_type = %(entity_type)s)
              AND (%(entity_id)s::bigint IS NULL OR l.entity_id = %(entity_id)s)
              AND (
                  l.actor_id = %(me)s
                  OR EXISTS (
                      SELECT 1
                      FROM core.conference_member m
                      WHERE m.person_id = %(me)s
                        AND m.role = 'CHAIR'
                        AND m.invitation_status = 'ACCEPTED'
                        AND (
                            (
                                l.entity_type = 'Conference'
                                AND l.entity_id = m.conference_id
                            )
                            OR (
                                l.entity_type = 'Track'
                                AND EXISTS (
                                    SELECT 1
                                    FROM core.track t
                                    WHERE t.track_id = l.entity_id
                                      AND t.conference_id = m.conference_id
                                )
                            )
                            OR (
                                l.entity_type = 'Submission'
                                AND EXISTS (
                                    SELECT 1
                                    FROM core.submission s
                                    JOIN core.track t
                                      ON t.track_id = s.track_id
                                    WHERE s.submission_id = l.entity_id
                                      AND t.conference_id = m.conference_id
                                )
                            )
                        )
                  )
              )
            ORDER BY l.log_id DESC
            LIMIT %(limit)s
            """,
            {"entity_type": entity_type, "entity_id": entity_id,
             "me": person_id, "limit": limit}).fetchall()
    keys = ("log_id", "actor_id", "action", "entity_type", "entity_id",
            "old_value", "new_value", "created_at")
    return [dict(zip(keys, r)) for r in rows]


@router.get("/submissions/{submission_id}/review-summary")
def review_summary(
    submission_id: int,
    person_id: int = Depends(current_person)
):
    from psycopg.rows import dict_row

    with db.get_conn() as conn:
        with conn.cursor(row_factory=dict_row) as cur:

            cur.execute(
                """
                SELECT
                    s.submission_id,
                    s.title,
                    s.status,
                    t.conference_id,

                    core.fn_t4_is_chair(
                        %(me)s, t.conference_id
                    ) AS authorized,

                    core.fn_t4_has_conflict(
                        %(me)s, s.submission_id
                    ) AS has_conflict,

                    1 + (
                        SELECT count(*)
                        FROM core.decision d
                        WHERE d.submission_id =
                            s.submission_id
                          AND d.type =
                            'REVISION_REQUESTED'
                    ) AS current_round,

                    p.k AS required_reviews,
                    p.max_revision_rounds,
                    core.fn_t4_revision_expired(
                        s.submission_id
                    ) AS revision_expired

                FROM core.submission s
                JOIN core.track t
                    ON t.track_id = s.track_id

                LEFT JOIN LATERAL (
                    SELECT k, max_revision_rounds
                    FROM core.conference_policy cp
                    WHERE cp.conference_id =
                        t.conference_id
                      AND cp.valid_from <= now()
                    ORDER BY cp.valid_from DESC
                    LIMIT 1
                ) p ON true

                WHERE s.submission_id = %(sid)s
                """,
                {
                    "me": person_id,
                    "sid": submission_id
                }
            )

            paper = cur.fetchone()

            if not paper or not paper["authorized"]:
                raise HTTPException(
                    404, "Bildiri bulunamadı."
                )

            if paper["has_conflict"]:
                raise HTTPException(
                    403,
                    "Bu bildiriyle çıkar çatışmanız var."
                )

            cur.execute(
                """
                SELECT *
                FROM core.v_t4_review_summary
                WHERE submission_id = %s
                ORDER BY round
                """,
                (submission_id,)
            )

            rounds = cur.fetchall()

            cur.execute(
                """
                SELECT *
                FROM core.v_t4_criterion_statistics
                WHERE submission_id = %s
                ORDER BY round, criterion_id
                """,
                (submission_id,)
            )

            criteria = cur.fetchall()

            paper.pop("authorized")
            paper.pop("has_conflict")

            return {
                "paper": paper,
                "rounds": rounds,
                "criteria": criteria
            }
