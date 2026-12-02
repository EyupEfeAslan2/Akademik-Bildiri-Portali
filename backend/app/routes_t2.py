
"""T2: Conference management and reviewer assignment API."""

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response
)

from psycopg.types.json import Jsonb

from .models_t2 import (
    ConferenceCreate,
    ConferenceCreated,
    PolicyUpdate,
    DeadlineUpdate,
    InvitationCreate,
    InvitationResponse,
    AssignmentCreate,
    AssignmentCreated,
    HistoryCreated
)

from .services_t2 import (
    db_session,
    get_actor,
    require_person,
    require_chair,
    require_submission_chair,
    require_track_chair
)


router = APIRouter(
    prefix="/t2",
    tags=["T2 - Conference and Assignment"]
)


# ==========================================
# 1. CONFERENCE MANAGEMENT
# ==========================================


@router.post(
    "/conferences",
    response_model=ConferenceCreated,
    status_code=201
)
def create_conference(
    data: ConferenceCreate,
    actor_id: int = Depends(get_actor)
):
    criteria = Jsonb([
        item.model_dump()
        for item in data.criteria
    ])

    with db_session() as conn:
        require_person(conn, actor_id)

        row = conn.execute(
            """
            SELECT core.fn_t2_create_conference(
                %s, %s, %s, %s, %s
            ) AS conference_id
            """,
            (
                data.name,
                data.year,
                actor_id,
                data.tracks,
                criteria
            )
        ).fetchone()

        return row


@router.get("/conferences")
def list_conferences(
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_person(conn, actor_id)

        return conn.execute(
            """
            SELECT
                c.conference_id,
                c.name,
                c.year,
                c.created_by,
                cm.role
            FROM core.conference AS c
            JOIN core.conference_member AS cm
                ON cm.conference_id = c.conference_id
            WHERE cm.person_id = %s
              AND cm.invitation_status = 'ACCEPTED'
              AND cm.role = 'CHAIR'
            ORDER BY c.year DESC, c.name
            """,
            (actor_id,)
        ).fetchall()


@router.get("/conferences/{conference_id}")
def get_conference(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        conference = conn.execute(
            """
            SELECT *
            FROM core.conference
            WHERE conference_id = %s
            """,
            (conference_id,)
        ).fetchone()

        tracks = conn.execute(
            """
            SELECT track_id, name
            FROM core.track
            WHERE conference_id = %s
            ORDER BY name
            """,
            (conference_id,)
        ).fetchall()

        criteria = conn.execute(
            """
            SELECT
                criterion_id,
                name,
                min_score,
                max_score
            FROM core.criterion
            WHERE conference_id = %s
            ORDER BY criterion_id
            """,
            (conference_id,)
        ).fetchall()

        return {
            "conference": conference,
            "tracks": tracks,
            "criteria": criteria
        }


# ==========================================
# 2. POLICY MANAGEMENT
# ==========================================


@router.get(
    "/conferences/{conference_id}/policy"
)
def get_policy(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        row = conn.execute(
            """
            SELECT *
            FROM core.fn_t2_get_current_policy(%s)
            """,
            (conference_id,)
        ).fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail="Policy not found"
            )

        return row


@router.put(
    "/conferences/{conference_id}/policy",
    response_model=HistoryCreated
)
def update_policy(
    conference_id: int,
    data: PolicyUpdate,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT core.fn_t2_update_policy(
                %s, %s, %s, %s, %s, %s, %s, %s
            ) AS valid_from
            """,
            (
                conference_id,
                actor_id,
                data.k,
                data.l,
                data.n,
                data.max_revision_rounds,
                data.grace_minutes,
                data.max_pdf_mb
            )
        ).fetchone()


@router.get(
    "/conferences/{conference_id}/policy-history"
)
def get_policy_history(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT
                cp.*,
                p.full_name AS changed_by_name
            FROM core.conference_policy AS cp
            JOIN core.person AS p
                ON p.person_id = cp.changed_by
            WHERE cp.conference_id = %s
            ORDER BY cp.valid_from DESC
            """,
            (conference_id,)
        ).fetchall()


# ==========================================
# 3. COMMITTEE AND INVITATIONS
# ==========================================


@router.get(
    "/conferences/{conference_id}/members"
)
def list_members(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT
                cm.person_id,
                p.full_name,
                p.orcid,
                cm.role,
                cm.invitation_status,
                cm.invited_at,
                cm.responded_at,
                cm.token_expires_at,
                cm.personal_max_load
            FROM core.conference_member AS cm
            JOIN core.person AS p
                ON p.person_id = cm.person_id
            WHERE cm.conference_id = %s
            ORDER BY cm.role, p.full_name
            """,
            (conference_id,)
        ).fetchall()


@router.get(
    "/conferences/{conference_id}/people/search"
)
def search_people(
    conference_id: int,
    q: str = Query(
        min_length=2,
        max_length=200
    ),
    actor_id: int = Depends(get_actor)
):
    pattern = f"%{q.strip()}%"

    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT
                p.person_id,
                p.full_name,
                p.orcid,
                pe.email
            FROM core.person AS p
            LEFT JOIN core.person_email AS pe
                ON pe.person_id = p.person_id
               AND pe.is_primary = TRUE
            WHERE (
                p.full_name ILIKE %s
                OR p.orcid ILIKE %s
                OR EXISTS (
                    SELECT 1
                    FROM core.person_email AS e
                    WHERE e.person_id = p.person_id
                      AND e.email ILIKE %s
                )
            )
            AND NOT EXISTS (
                SELECT 1
                FROM core.conference_member AS cm
                WHERE cm.conference_id = %s
                  AND cm.person_id = p.person_id
            )
            ORDER BY p.full_name
            LIMIT 50
            """,
            (
                pattern,
                pattern,
                pattern,
                conference_id
            )
        ).fetchall()


@router.post(
    "/conferences/{conference_id}/invitations",
    status_code=201
)
def invite_member(
    conference_id: int,
    data: InvitationCreate,
    response: Response,
    actor_id: int = Depends(get_actor)
):
    response.headers["Cache-Control"] = "no-store"

    with db_session() as conn:

        return conn.execute(
            """
            SELECT core.fn_t2_invite_member(
                %s, %s, %s, %s, %s
            ) AS invitation_token
            """,
            (
                conference_id,
                data.person_id,
                actor_id,
                data.role,
                data.valid_hours
            )
        ).fetchone()


@router.post("/invitations/respond")
def respond_invitation(
    data: InvitationResponse,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_person(conn, actor_id)

        return conn.execute(
            """
            SELECT core.fn_t2_respond_invitation(
                %s, %s, %s, %s
            ) AS invitation_status
            """,
            (
                data.conference_id,
                actor_id,
                data.token,
                data.accept
            )
        ).fetchone()


# ==========================================
# 4. SUBMISSION AND REVIEWER ASSIGNMENTS
# ==========================================


@router.get(
    "/conferences/{conference_id}/submissions"
)
def list_submissions(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT
                s.submission_id,
                s.title,
                s.status,
                s.created_at,
                t.name AS track_name
            FROM core.submission AS s
            JOIN core.track AS t
                ON t.track_id = s.track_id
            WHERE t.conference_id = %s
            ORDER BY s.created_at DESC
            """,
            (conference_id,)
        ).fetchall()


@router.get(
    "/submissions/{submission_id}/eligible-reviewers"
)
def eligible_reviewers(
    submission_id: int,
    round_no: int = Query(
        default=1, alias="round", ge=1, le=2
    ),
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_submission_chair(
            conn, submission_id, actor_id
        )

        return conn.execute(
            """
            SELECT *
            FROM core.fn_t2_eligible_reviewers(%s, %s)
            """,
            (submission_id, round_no)
        ).fetchall()


@router.post(
    "/submissions/{submission_id}/assignments",
    response_model=AssignmentCreated,
    status_code=201
)
def assign_reviewer(
    submission_id: int,
    data: AssignmentCreate,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_submission_chair(
            conn, submission_id, actor_id
        )

        return conn.execute(
            """
            SELECT core.fn_t2_assign_reviewer(
                %s, %s, %s, %s, %s, %s
            ) AS assignment_id
            """,
            (
                submission_id,
                data.reviewer_id,
                actor_id,
                data.round,
                data.is_additional,
                data.reason
            )
        ).fetchone()


@router.get(
    "/submissions/{submission_id}/assignments"
)
def list_assignments(
    submission_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_submission_chair(
            conn, submission_id, actor_id
        )

        return conn.execute(
            """
            SELECT
                ra.assignment_id,
                ra.reviewer_id,
                p.full_name AS reviewer_name,
                e.email AS reviewer_email,
                CASE
                    WHEN ra.status = 'CANCELLED'
                        THEN 'CANCELLED'
                    WHEN r.submitted_at IS NOT NULL
                        THEN 'COMPLETED'
                    ELSE 'PENDING'
                END AS evaluation_status,
                ra.round,
                ra.status,
                ra.is_additional,
                ra.reason,
                ra.assigned_by
            FROM core.review_assignment AS ra
            JOIN core.person AS p
                ON p.person_id = ra.reviewer_id
            LEFT JOIN core.person_email AS e
                ON e.person_id = ra.reviewer_id
               AND e.is_primary
            LEFT JOIN core.review AS r
                ON r.assignment_id = ra.assignment_id
            WHERE ra.submission_id = %s
            ORDER BY ra.round, ra.assignment_id
            """,
            (submission_id,)
        ).fetchall()


# ==========================================
# 5. DEADLINE MANAGEMENT
# ==========================================


@router.get(
    "/conferences/{conference_id}/deadlines"
)
def get_deadlines(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT DISTINCT ON (
                td.track_id, td.deadline_type
            )
                td.track_id,
                t.name AS track_name,
                td.deadline_type,
                td.due_at,
                td.valid_from
            FROM core.track_deadline AS td
            JOIN core.track AS t
                ON t.track_id = td.track_id
            WHERE t.conference_id = %s
              AND td.valid_from <= clock_timestamp()
            ORDER BY
                td.track_id,
                td.deadline_type,
                td.valid_from DESC
            """,
            (conference_id,)
        ).fetchall()


@router.put(
    "/tracks/{track_id}/deadlines",
    response_model=HistoryCreated
)
def set_deadline(
    track_id: int,
    data: DeadlineUpdate,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_track_chair(
            conn, track_id, actor_id
        )

        return conn.execute(
            """
            SELECT core.fn_t2_set_deadline(
                %s, %s, %s, %s
            ) AS valid_from
            """,
            (
                track_id,
                data.deadline_type,
                data.due_at,
                actor_id
            )
        ).fetchone()


# ==========================================
# 6. CONFERENCE REPORTS
# ==========================================


@router.get(
    "/conferences/{conference_id}/workload"
)
def workload_report(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT *
            FROM core.fn_t2_workload_report(%s)
            """,
            (conference_id,)
        ).fetchall()


@router.get(
    "/conferences/{conference_id}/deadline-history"
)
def deadline_history(
    conference_id: int,
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT *
            FROM core.fn_t2_deadline_history(%s)
            """,
            (conference_id,)
        ).fetchall()


@router.get(
    "/conferences/{conference_id}/under-reviewed"
)
def under_reviewed(
    conference_id: int,
    round_no: int = Query(
        default=1, alias="round", ge=1, le=2
    ),
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_chair(
            conn, conference_id, actor_id
        )

        return conn.execute(
            """
            SELECT *
            FROM core.fn_t2_under_reviewed(%s, %s)
            """,
            (conference_id, round_no)
        ).fetchall()


# ==========================================
# 6. EMAIL INVITATIONS AND ACCOUNT ACTIVATION
# ==========================================

from .models_t2 import EmailInvitationCreate, InvitationActivate
from .auth import hash_password, make_token, MAX_PASSWORD_BYTES
from .routes_t1 import clean_email


@router.post(
    "/conferences/{conference_id}/invitations/by-email",
    status_code=201
)
def invite_by_email(
    conference_id: int,
    data: EmailInvitationCreate,
    response: Response,
    actor_id: int = Depends(get_actor)
):
    response.headers["Cache-Control"] = "no-store"
    email = clean_email(data.email)

    with db_session() as conn:

        # Authorize and lock before creating any account.
        require_chair(conn, conference_id, actor_id)

        conn.execute(
            "SELECT core.fn_t2_require_chair(%s, %s)",
            (conference_id, actor_id)
        )

        person = conn.execute(
            """
            SELECT p.person_id, p.password_hash
            FROM core.person p
            JOIN core.person_email e
              ON e.person_id = p.person_id
            WHERE e.email = %s
            """,
            (email,)
        ).fetchone()

        created = person is None

        if created:
            person = conn.execute(
                """
                INSERT INTO core.person (full_name)
                VALUES (%s)
                RETURNING person_id, password_hash
                """,
                (data.full_name,)
            ).fetchone()

            conn.execute(
                """
                INSERT INTO core.person_email (
                    email, person_id, is_primary
                )
                VALUES (%s, %s, TRUE)
                """,
                (email, person["person_id"])
            )

        pid = person["person_id"]

        invitation = conn.execute(
            """
            SELECT core.fn_t2_invite_member(
                %s, %s, %s, %s, %s
            ) AS invitation_token
            """,
            (
                conference_id,
                pid,
                actor_id,
                data.role,
                data.valid_hours
            )
        ).fetchone()

        return {
            "person_id": pid,
            "account_created": created,
            "activation_required":
                person["password_hash"] is None,
            "invitation_token":
                invitation["invitation_token"]
        }


@router.post("/invitations/activate")
def activate_invitation(
    data: InvitationActivate,
    response: Response
):
    response.headers["Cache-Control"] = "no-store"
    email = clean_email(data.email)

    if len(data.password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise HTTPException(
            422, "Parola 72 bayttan uzun olamaz."
        )

    with db_session() as conn:

        # Use the same conference-first lock order
        # as fn_t2_respond_invitation.
        conn.execute(
            """
            SELECT conference_id
            FROM core.conference
            WHERE conference_id = %s
            FOR UPDATE
            """,
            (data.conference_id,)
        )

        invitation = conn.execute(
            """
            SELECT cm.person_id
            FROM core.conference_member cm
            JOIN core.person_email e
              ON e.person_id = cm.person_id
            WHERE cm.conference_id = %s
              AND e.email = %s
              AND cm.invitation_status = 'INVITED'
              AND cm.invite_token_hash =
                  core.fn_t2_token_hash(%s)
              AND cm.token_expires_at > clock_timestamp()
            FOR UPDATE OF cm
            """,
            (
                data.conference_id,
                email,
                data.token
            )
        ).fetchone()

        if invitation is None:
            raise HTTPException(
                400, "Geçersiz veya süresi dolmuş davet."
            )

        pid = invitation["person_id"]

        person = conn.execute(
            """
            SELECT password_hash
            FROM core.person
            WHERE person_id = %s
            FOR NO KEY UPDATE
            """,
            (pid,)
        ).fetchone()

        if person["password_hash"] is not None:
            raise HTTPException(
                409,
                "Hesabınız zaten aktif. Giriş yaparak daveti yanıtlayın."
            )

        password_hash = hash_password(data.password)

        conn.execute(
            """
            UPDATE core.person
            SET password_hash = %s
            WHERE person_id = %s
              AND password_hash IS NULL
            """,
            (password_hash, pid)
        )

        result = conn.execute(
            """
            SELECT core.fn_t2_respond_invitation(
                %s, %s, %s, %s
            ) AS invitation_status
            """,
            (
                data.conference_id,
                pid,
                data.token,
                data.accept
            )
        ).fetchone()

    return {
        "person_id": pid,
        "token": make_token(pid),
        "invitation_status": result["invitation_status"]
    }


# Accepted conference roles for navigation
@router.get("/me/roles")
def my_conference_roles(
    actor_id: int = Depends(get_actor)
):
    with db_session() as conn:
        require_person(conn, actor_id)

        rows = conn.execute("""
            SELECT DISTINCT role
            FROM core.conference_member
            WHERE person_id = %s
              AND invitation_status = 'ACCEPTED'
            ORDER BY role
        """, (actor_id,)).fetchall()

        return {
            "roles": [row["role"] for row in rows]
        }


# Conference reporting
@router.get("/conferences/{conference_id}/reports/{report_name}")
def conference_report(
    conference_id: int,
    report_name: str,
    actor_id: int = Depends(get_actor)
):
    from pathlib import Path
    from fastapi import HTTPException

    reports = {
        "late-reviews": "q_t3_late_reviews.sql",
        "disagreement": "q_t3_score_disagreement.sql",
        "acceptance-rate": "q_t4_acceptance_rate_per_track.sql"
    }

    if report_name not in reports:
        raise HTTPException(404, "Rapor bulunamadı.")

    with db_session() as conn:
        require_chair(conn, conference_id, actor_id)

        folder = Path(__file__).resolve().parents[2] / "db" / "queries"

        sql = (folder / reports[report_name]).read_text(
            encoding="utf-8-sig"
        )

        if report_name == "acceptance-rate":
            sql = sql.strip().removesuffix(";")
            sql = f"""
                SELECT report.*
                FROM ({sql}) AS report
                JOIN core.track t USING (track_id)
                WHERE t.conference_id = %(conference_id)s
                ORDER BY report.track_id
            """

        return conn.execute(
            sql,
            {"conference_id": conference_id}
        ).fetchall()
