
import time
import uuid

from pathlib import Path
from queue import Queue
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from psycopg import sql
from psycopg.types.json import Jsonb

from tests.conftest import URL
from tests.t2.test_t2_conference_conflict import create_person

from tests.t2.test_t2_assignment import (
    create_reviewer,
    create_submission,
    assign
)


# Isolated database for committed test data
@pytest.fixture
def isolated_db():
    db_name = f"t2_test_{uuid.uuid4().hex}"

    root = Path(__file__).resolve().parents[2]
    migrations = root / "db" / "migrations"

    with psycopg.connect(
        URL, autocommit=True
    ) as admin:

        admin.execute(
            sql.SQL("CREATE DATABASE {}").format(
                sql.Identifier(db_name)
            )
        )

        try:
            with psycopg.connect(
                URL,
                dbname=db_name,
                autocommit=True
            ) as conn:

                for path in sorted(
                    migrations.glob("*.sql")
                ):
                    with conn.transaction():
                        conn.execute(
                            path.read_text(
                                encoding="utf-8-sig"
                            )
                        )

            yield db_name

        finally:
            admin.execute(
                sql.SQL("DROP DATABASE {}").format(
                    sql.Identifier(db_name)
                )
            )


def test_concurrent_reviewer_load(isolated_db):
    db_name = isolated_db

    # 1. Prepare committed test data
    with psycopg.connect(
        URL, dbname=db_name
    ) as conn:

        chair_a = create_person(conn)
        chair_b = create_person(conn)

        conference_id = conn.execute(
            """
            SELECT core.fn_t2_create_conference(
                'Concurrency Test',
                2026, %s, %s, %s
            )
            """,
            (
                chair_a,
                ["Software Engineering"],
                Jsonb([
                    {
                        "name": "Quality",
                        "min_score": 1,
                        "max_score": 5
                    }
                ])
            )
        ).fetchone()[0]

        track_id = conn.execute(
            """
            SELECT track_id
            FROM core.track
            WHERE conference_id = %s
            """,
            (conference_id,)
        ).fetchone()[0]

        conference = (
            conference_id, chair_a, track_id
        )

        # Invite and activate the second chair
        token = conn.execute(
            """
            SELECT core.fn_t2_invite_member(
                %s, %s, %s, 'CHAIR', 72
            )
            """,
            (conference_id, chair_b, chair_a)
        ).fetchone()[0]

        conn.execute(
            """
            SELECT core.fn_t2_respond_invitation(
                %s, %s, %s, TRUE
            )
            """,
            (conference_id, chair_b, token)
        )

        # Use L = 1 for a minimal concurrency test
        conn.execute(
            """
            SELECT core.fn_t2_update_policy(
                %s, %s, 3, 1, 3, 1
            )
            """,
            (conference_id, chair_a)
        )

        reviewer_id = create_reviewer(
            conn, conference
        )

        author_id = create_person(conn)

        paper_a = create_submission(
            conn, conference, author_id
        )

        paper_b = create_submission(
            conn, conference, author_id
        )

    # Setup transaction is committed here
    pid_queue = Queue()

    # 2. Second independent database connection
    def second_assignment():
        try:
            with psycopg.connect(
                URL, dbname=db_name
            ) as second:

                second.execute(
                    "SET LOCAL lock_timeout = '10s'"
                )

                pid_queue.put(
                    second.info.backend_pid
                )

                assign(
                    second,
                    paper_b,
                    reviewer_id,
                    chair_b
                )

            return "SUCCESS"

        except psycopg.Error as error:
            return error.diag.message_primary

    # 3. First transaction holds the lock
    with psycopg.connect(
        URL, dbname=db_name
    ) as first:

        assign(
            first,
            paper_a,
            reviewer_id,
            chair_a
        )

        with ThreadPoolExecutor(
            max_workers=1
        ) as pool:

            future = pool.submit(
                second_assignment
            )

            second_pid = pid_queue.get(timeout=5)

            blocked = False
            deadline = time.monotonic() + 5

            # Verify actual blocking in PostgreSQL
            while time.monotonic() < deadline:
                blockers = first.execute(
                    "SELECT pg_blocking_pids(%s)",
                    (second_pid,)
                ).fetchone()[0]

                if first.info.backend_pid in blockers:
                    blocked = True
                    break

                time.sleep(0.05)

            # 4. Release the lock
            first.commit()

            result = future.result(timeout=15)

    # 5. Verify both concurrency and business rule
    assert blocked, "Second transaction did not wait"

    assert "Reviewer workload limit reached" in result

    with psycopg.connect(
        URL, dbname=db_name
    ) as conn:

        load = conn.execute(
            """
            SELECT core.fn_t2_reviewer_load(%s, %s)
            """,
            (conference_id, reviewer_id)
        ).fetchone()[0]

        assert load == 1
