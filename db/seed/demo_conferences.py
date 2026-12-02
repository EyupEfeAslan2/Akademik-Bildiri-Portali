"""Repeatable local demonstration conference seed."""

import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import manage
import psycopg
from psycopg.types.json import Jsonb


CONFERENCES = [
    (
        "[DEMO] Yapay Zekâ ve Veri Bilimi",
        ["Makine Öğrenmesi", "Veri Madenciliği"],
        3, 5, 3
    ),
    (
        "[DEMO] Siber Güvenlik",
        ["Ağ Güvenliği", "Kriptografi"],
        2, 3, 5
    ),
    (
        "[DEMO] Yazılım Teknolojileri",
        ["Yazılım Mimarisi", "Mobil Uygulamalar"],
        4, 6, 2
    )
]

CRITERIA = [
    {"name": "Özgünlük", "min_score": 1, "max_score": 5},
    {"name": "Teknik Kalite", "min_score": 1, "max_score": 5},
    {"name": "Bilimsel Katkı", "min_score": 1, "max_score": 5},
    {"name": "Yazım ve Sunum", "min_score": 1, "max_score": 5}
]

DEADLINES = {
    "SUBMISSION": 14,
    "REVIEW": 21,
    "REVISION": 28,
    "CAMERA_READY": 35
}


def main():
    results = []

    with psycopg.connect(manage.URL) as c:
        database = c.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if database != "portal_t1234_integration":
            raise RuntimeError("Wrong database")

        c.execute("SELECT pg_advisory_xact_lock(303, 12)")

        chair = c.execute("""
            SELECT p.person_id
            FROM core.person p
            JOIN core.person_email e USING (person_id)
            WHERE e.email = 'demo-chair@example.com'
              AND p.password_hash IS NOT NULL
        """).fetchone()

        if not chair:
            raise RuntimeError("Demo chair not found")

        chair_id = chair[0]

        reviewers = []

        for i in range(1, 11):
            email = f"demo-reviewer{i:02d}@example.com"

            row = c.execute("""
                SELECT p.person_id
                FROM core.person p
                JOIN core.person_email e USING (person_id)
                WHERE e.email = %s
                  AND p.password_hash IS NOT NULL
            """, (email,)).fetchone()

            if not row:
                raise RuntimeError(f"Missing reviewer: {email}")

            reviewers.append(row[0])

        for name, tracks, k, l, n in CONFERENCES:

            existing = c.execute("""
                SELECT conference_id
                FROM core.conference
                WHERE name = %s
                  AND year = 2026
                  AND created_by = %s
            """, (name, chair_id)).fetchall()

            if len(existing) > 1:
                raise RuntimeError(f"Duplicate conference: {name}")

            if existing:
                cid = existing[0][0]
                state = "EXISTING"

            else:
                cid = c.execute("""
                    SELECT core.fn_t2_create_conference(
                        %s, %s, %s, %s, %s
                    )
                """, (
                    name, 2026, chair_id,
                    tracks, Jsonb(CRITERIA)
                )).fetchone()[0]

                state = "CREATED"

                if (k, l, n) != (3, 5, 3):
                    c.execute("""
                        SELECT core.fn_t2_update_policy(
                            %s, %s, %s, %s, %s, %s
                        )
                    """, (
                        cid, chair_id, k, l, n, 1
                    ))

                track_rows = c.execute("""
                    SELECT track_id, name
                    FROM core.track
                    WHERE conference_id = %s
                """, (cid,)).fetchall()

                now = datetime.now(timezone.utc)

                for tid, track_name in track_rows:
                    for kind, days in DEADLINES.items():
                        c.execute("""
                            SELECT core.fn_t2_set_deadline(
                                %s, %s, %s, %s
                            )
                        """, (
                            tid,
                            kind,
                            now + timedelta(days=days),
                            chair_id
                        ))

            c.execute("""
                SELECT core.fn_t2_require_chair(%s, %s)
            """, (cid, chair_id))

            for pid in reviewers:
                member = c.execute("""
                    SELECT role, invitation_status
                    FROM core.conference_member
                    WHERE conference_id = %s
                      AND person_id = %s
                """, (cid, pid)).fetchone()

                if member is None:
                    invitation = c.execute("""
                        SELECT core.fn_t2_invite_member(
                            %s, %s, %s, 'REVIEWER', 72
                        )
                    """, (
                        cid, pid, chair_id
                    )).fetchone()[0]

                    status = c.execute("""
                        SELECT core.fn_t2_respond_invitation(
                            %s, %s, %s, true
                        )
                    """, (
                        cid, pid, invitation
                    )).fetchone()[0]

                    assert status == "ACCEPTED"

                elif member != ("REVIEWER", "ACCEPTED"):
                    raise RuntimeError(
                        f"Membership mismatch: {cid}/{pid}"
                    )

            policy = c.execute("""
                SELECT k, l, n
                FROM core.fn_t2_get_current_policy(%s)
            """, (cid,)).fetchone()

            member_count = c.execute("""
                SELECT count(*)
                FROM core.conference_member
                WHERE conference_id = %s
                  AND role = 'REVIEWER'
                  AND invitation_status = 'ACCEPTED'
            """, (cid,)).fetchone()[0]

            track_rows = c.execute("""
                SELECT track_id, name
                FROM core.track
                WHERE conference_id = %s
                ORDER BY track_id
            """, (cid,)).fetchall()

            results.append((
                cid, name, state, policy,
                member_count, track_rows
            ))

    print("\nDEMO CONFERENCES READY")

    for cid, name, state, policy, count, tracks in results:
        print(f"\n{cid} | {name} | {state}")
        print(f"K={policy[0]} L={policy[1]} N={policy[2]}")
        print(f"Accepted reviewers: {count}")

        for tid, track_name in tracks:
            print(f"  Track {tid}: {track_name}")


if __name__ == "__main__":
    main()
