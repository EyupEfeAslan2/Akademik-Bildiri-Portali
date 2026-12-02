import csv
import json
import sys
from pathlib import Path
from statistics import median

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import manage

OUTPUT = ROOT / "db" / "benchmarks" / "results"
OUTPUT.mkdir(parents=True, exist_ok=True)

INDEXES = {
    "idx_t3_publication_author_person": """
        CREATE INDEX idx_t3_publication_author_person
        ON core.publication_author
        (person_id, publication_id)
    """,
    "idx_t2_assignment_reviewer": """
        CREATE INDEX idx_t2_assignment_reviewer
        ON core.review_assignment
        (reviewer_id, submission_id)
    """,
    "idx_t2_assignment_round": """
        CREATE INDEX idx_t2_assignment_round
        ON core.review_assignment
        (submission_id, round)
    """,
    "idx_t1_authorship_person": """
        CREATE INDEX idx_t1_authorship_person
        ON core.authorship
        (person_id, submission_id)
    """
}


def scans(node):
    result = []

    if "Scan" in node["Node Type"]:
        result.append(
            node["Node Type"]
            + ": "
            + node.get(
                "Index Name",
                node.get("Relation Name", "")
            )
        )

    for child in node.get("Plans", []):
        result.extend(scans(child))

    return result


def measure(conn, name, query, params, phase):
    # Warm-up, excluded from the measurement.
    conn.execute(query, params, prepare=False).fetchall()

    plans = []

    for _ in range(5):
        document = conn.execute(
            "EXPLAIN (ANALYZE, BUFFERS, "
            "FORMAT JSON, TIMING OFF) " + query,
            params,
            prepare=False
        ).fetchone()[0]

        plans.append(document[0])

    times = [
        p["Execution Time"]
        for p in plans
    ]

    representative = sorted(
        plans,
        key=lambda p: p["Execution Time"]
    )[2]

    root = representative["Plan"]

    result = {
        "median_ms": median(times),
        "samples_ms": times,
        "shared_hit_blocks":
            root.get("Shared Hit Blocks", 0),
        "shared_read_blocks":
            root.get("Shared Read Blocks", 0),
        "scans": scans(root),
        "plans": plans
    }

    print(
        f"{phase:8} {name:30} "
        f"{result['median_ms']:10.4f} ms",
        flush=True
    )

    return result


with psycopg.connect(manage.URL) as conn:

    database = conn.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    assert database == "portal_perf_20261202", database

    existing = {
        r[0] for r in conn.execute("""
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'core'
        """)
    }

    assert not existing.intersection(INDEXES), \
        "Candidate indexes already exist; baseline invalid."

    conn.execute("SET jit = off")

    sid = conn.execute("""
        SELECT submission_id
        FROM core.submission
        WHERE title = 'Perf Paper 2'
    """).fetchone()[0]

    cid = conn.execute("""
        SELECT conference_id
        FROM core.conference
        WHERE name = 'Performance Benchmark'
    """).fetchone()[0]

    reviewer = conn.execute("""
        SELECT person_id
        FROM core.person
        WHERE full_name = 'Perf Reviewer 8000'
    """).fetchone()[0]

    assigned_reviewer = conn.execute("""
        SELECT person_id
        FROM core.person
        WHERE full_name = 'Perf Reviewer 4'
    """).fetchone()[0]

    author = conn.execute("""
        SELECT person_id
        FROM core.person
        WHERE full_name = 'Perf Author 2'
    """).fetchone()[0]

    queries = {
        "conflict_function": (
            """
            SELECT core.fn_t2_has_conflict(%s, %s)
            """,
            (sid, reviewer)
        ),
        "publication_lookup": (
            """
            SELECT publication_id
            FROM core.publication_author
            WHERE person_id = %s
            """,
            (author,)
        ),
        "reviewer_workload": (
            """
            SELECT core.fn_t2_reviewer_load(%s, %s)
            """,
            (cid, assigned_reviewer)
        ),
        "reviewer_assignments": (
            """
            SELECT submission_id, round, status
            FROM core.review_assignment
            WHERE reviewer_id = %s
            """,
            (assigned_reviewer,)
        ),
        "round_reviews": (
            """
            SELECT a.assignment_id, r.submitted_at
            FROM core.review_assignment a
            JOIN core.review r USING (assignment_id)
            WHERE a.submission_id = %s
              AND a.round = 1
              AND a.status <> 'CANCELLED'
            """,
            (sid,)
        ),
        "author_submissions": (
            """
            SELECT s.submission_id, s.title, s.status
            FROM core.authorship a
            JOIN core.submission s USING (submission_id)
            WHERE a.person_id = %s
            """,
            (author,)
        ),
        "under_reviewed": (
            """
            SELECT *
            FROM core.fn_t2_under_reviewed(%s, 1)
            """,
            (cid,)
        )
    }

    assert conn.execute(
        *queries["conflict_function"]
    ).fetchone()[0] is True

    print("Database:", database)
    print("PostgreSQL:", conn.execute(
        "SHOW server_version"
    ).fetchone()[0])

    before_size = conn.execute("""
        SELECT sum(pg_relation_size(indexrelid))
        FROM pg_stat_user_indexes
        WHERE schemaname = 'core'
    """).fetchone()[0]

    before = {}
    after = {}
    expected = {}

    print("\n===== BEFORE INDEXES =====")

    for name, (query, params) in queries.items():
        expected[name] = sorted(
            map(repr, conn.execute(
                query, params
            ).fetchall())
        )

        before[name] = measure(
            conn, name, query, params, "BEFORE"
        )

    (OUTPUT / "before.json").write_text(
        json.dumps(before, indent=2),
        encoding="utf-8"
    )

    print("\n===== CREATING CANDIDATE INDEXES =====")

    for name, ddl in INDEXES.items():
        conn.execute(ddl)
        print("Created:", name)

    after_size = conn.execute("""
        SELECT sum(pg_relation_size(indexrelid))
        FROM pg_stat_user_indexes
        WHERE schemaname = 'core'
    """).fetchone()[0]

    print("\n===== AFTER INDEXES =====")

    for name, (query, params) in queries.items():

        actual = sorted(
            map(repr, conn.execute(
                query, params
            ).fetchall())
        )

        assert actual == expected[name], name

        after[name] = measure(
            conn, name, query, params, "AFTER"
        )

    (OUTPUT / "after.json").write_text(
        json.dumps(after, indent=2),
        encoding="utf-8"
    )

    print("\n===== COMPARISON =====")

    with (OUTPUT / "comparison.csv").open(
        "w", newline="", encoding="utf-8"
    ) as f:

        writer = csv.writer(f)

        writer.writerow([
            "query",
            "before_ms",
            "after_ms",
            "improvement_percent",
            "speedup"
        ])

        for name in queries:
            old = before[name]["median_ms"]
            new = after[name]["median_ms"]

            improvement = (
                (old - new) / old * 100
            ) if old else 0

            speedup = old / new if new else None

            writer.writerow([
                name, old, new,
                improvement, speedup
            ])

            print(
                f"\n{name}:"
                f"\n  Before: {old:.4f} ms"
                f"\n  After:  {new:.4f} ms"
                f"\n  Improvement: {improvement:.2f}%"
                f"\n  Speedup: {speedup:.2f}x"
                if speedup is not None
                else f"\n{name}: below timing resolution"
            )

            print("  Before scans:",
                  before[name]["scans"])

            print("  After scans:",
                  after[name]["scans"])

    print("\nIndex storage before:", before_size, "bytes")
    print("Index storage after: ", after_size, "bytes")
    print("Additional storage:  ",
          after_size - before_size, "bytes")

    print("\nQuery result equivalence: PASSED")
    print("Benchmark completed.")
