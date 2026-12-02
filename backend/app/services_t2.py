
"""T2: Database access and authorization helpers."""

import logging

from contextlib import contextmanager

import psycopg

from psycopg.rows import dict_row
from fastapi import HTTPException

from .db import get_conn


logger = logging.getLogger(__name__)


from .auth import current_person as get_actor


# One database transaction per operation
@contextmanager
def db_session():
    try:
        with get_conn() as conn:
            conn.row_factory = dict_row

            yield conn

    except psycopg.errors.RaiseException as error:
        raise HTTPException(
            status_code=409,
            detail=error.diag.message_primary
        ) from error

    except psycopg.errors.UniqueViolation as error:
        raise HTTPException(
            status_code=409,
            detail="Record already exists"
        ) from error

    except psycopg.errors.ForeignKeyViolation as error:
        raise HTTPException(
            status_code=409,
            detail="Referenced record does not exist"
        ) from error

    except psycopg.errors.CheckViolation as error:
        raise HTTPException(
            status_code=422,
            detail="Database constraint violated"
        ) from error

    except psycopg.errors.InsufficientPrivilege as error:
        raise HTTPException(
            status_code=403,
            detail="Database access denied"
        ) from error

    except psycopg.OperationalError as error:
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable"
        ) from error

    except psycopg.Error as error:
        logger.error(
            "T2 database error, SQLSTATE: %s",
            error.sqlstate
        )

        raise HTTPException(
            status_code=500,
            detail="Database operation failed"
        ) from error


# Verify the person exists
def require_person(conn, person_id):
    row = conn.execute(
        """
        SELECT person_id
        FROM core.person
        WHERE person_id = %s
        """,
        (person_id,)
    ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=401,
            detail="Person not found"
        )


# Read-only authorization check
def require_chair(conn, conference_id, actor_id):
    row = conn.execute(
        """
        SELECT 1
        FROM core.conference_member
        WHERE conference_id = %s
          AND person_id = %s
          AND role = 'CHAIR'
          AND invitation_status = 'ACCEPTED'
        """,
        (conference_id, actor_id)
    ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=403,
            detail="Chair access required"
        )


# Find a submission's conference and verify access
def require_submission_chair(
    conn,
    submission_id,
    actor_id
):
    row = conn.execute(
        """
        SELECT t.conference_id
        FROM core.submission AS s
        JOIN core.track AS t
            ON t.track_id = s.track_id
        WHERE s.submission_id = %s
        """,
        (submission_id,)
    ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Submission not found"
        )

    conference_id = row["conference_id"]

    require_chair(
        conn,
        conference_id,
        actor_id
    )

    return conference_id


# Find a track's conference and verify access
def require_track_chair(
    conn,
    track_id,
    actor_id
):
    row = conn.execute(
        """
        SELECT conference_id
        FROM core.track
        WHERE track_id = %s
        """,
        (track_id,)
    ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Track not found"
        )

    conference_id = row["conference_id"]

    require_chair(
        conn,
        conference_id,
        actor_id
    )

    return conference_id
