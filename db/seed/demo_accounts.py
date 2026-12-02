"""Repeatable local demonstration account seed."""

import argparse
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2])
)

import manage
import psycopg

from backend.app.auth import (
    hash_password,
    check_password
)


ACCOUNTS = [
    ("Selim Arslan", "demo-chair", "CHAIR"),
    ("Deniz Aksoy", "demo-author", None),
    ("Ahmet Yılmaz", "demo-reviewer01", "REVIEWER"),
    ("Elif Kaya", "demo-reviewer02", "REVIEWER"),
    ("Mehmet Demir", "demo-reviewer03", "REVIEWER"),
    ("Zeynep Çelik", "demo-reviewer04", "REVIEWER"),
    ("Burak Aydın", "demo-reviewer05", "REVIEWER"),
    ("Ece Şahin", "demo-reviewer06", "REVIEWER"),
    ("Emre Yıldız", "demo-reviewer07", "REVIEWER"),
    ("Selin Koç", "demo-reviewer08", "REVIEWER"),
    ("Can Özdemir", "demo-reviewer09", "REVIEWER"),
    ("Derya Kurt", "demo-reviewer10", "REVIEWER")
]


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--conference", type=int, required=True)
    parser.add_argument("--chair", type=int, required=True)

    args = parser.parse_args()

    password = getpass("Demo parolasi: ")

    if len(password) < 8 or len(password.encode()) > 72:
        raise ValueError("Gecersiz parola uzunlugu")

    results = []

    with psycopg.connect(manage.URL) as conn:

        database = conn.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if database != "portal_t1234_integration":
            raise RuntimeError("Wrong database")

        conn.execute(
            "SELECT core.fn_t2_require_chair(%s, %s)",
            (args.conference, args.chair)
        )

        for name, username, role in ACCOUNTS:

            email = username + "@example.com"

            existing = conn.execute("""
                SELECT p.person_id,
                       p.full_name,
                       p.password_hash
                FROM core.person p
                JOIN core.person_email e USING (person_id)
                WHERE e.email = %s
            """, (email,)).fetchone()

            if existing:
                pid, old_name, old_hash = existing

                if (
                    old_name != name
                    or not check_password(password, old_hash)
                ):
                    raise RuntimeError(
                        f"Existing account mismatch: {email}"
                    )

                state = "EXISTING"

            else:
                pid = conn.execute("""
                    INSERT INTO core.person (
                        full_name, password_hash
                    )
                    VALUES (%s, %s)
                    RETURNING person_id
                """, (
                    name,
                    hash_password(password)
                )).fetchone()[0]

                conn.execute("""
                    INSERT INTO core.person_email (
                        email, person_id, is_primary
                    )
                    VALUES (%s, %s, true)
                """, (email, pid))

                state = "CREATED"

            if role:
                member = conn.execute("""
                    SELECT role, invitation_status
                    FROM core.conference_member
                    WHERE conference_id = %s
                      AND person_id = %s
                """, (
                    args.conference, pid
                )).fetchone()

                if member is None:
                    invitation = conn.execute("""
                        SELECT core.fn_t2_invite_member(
                            %s, %s, %s, %s, 72
                        )
                    """, (
                        args.conference,
                        pid,
                        args.chair,
                        role
                    )).fetchone()[0]

                    status = conn.execute("""
                        SELECT core.fn_t2_respond_invitation(
                            %s, %s, %s, true
                        )
                    """, (
                        args.conference,
                        pid,
                        invitation
                    )).fetchone()[0]

                    assert status == "ACCEPTED"

                elif member != (role, "ACCEPTED"):
                    raise RuntimeError(
                        f"Membership mismatch: {email}"
                    )

            results.append((
                pid, name, email, role or "AUTHOR", state
            ))

    print("\nDEMO ACCOUNTS READY")
    print("-" * 90)

    for pid, name, email, role, state in results:
        print(f"{pid} | {name:18} | {email:32} | {role:8} | {state}")

    print("\nTotal:", len(results))


if __name__ == "__main__":
    main()
