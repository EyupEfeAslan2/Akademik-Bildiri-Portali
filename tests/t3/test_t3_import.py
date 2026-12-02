import uuid

import psycopg
import pytest
from psycopg.types.json import Jsonb


def test_import_role_can_stage_records(conn):
    batch = uuid.uuid4()

    conn.execute("SET LOCAL ROLE app_import")

    conn.execute(
        """
        INSERT INTO staging.dblp_import_batch (
            batch_id, source_name
        )
        VALUES (%s, 'test.xml')
        """,
        (batch,)
    )

    conn.execute(
        """
        INSERT INTO staging.dblp_raw (
            batch_id, row_no, raw_record
        )
        VALUES (%s, 1, %s)
        """,
        (
            batch,
            Jsonb({
                "key": "test/paper",
                "year": "invalid"
            })
        )
    )

    conn.execute(
        """
        INSERT INTO staging.dblp_import_error (
            batch_id, row_no, reason
        )
        VALUES (%s, 1, 'Invalid publication year')
        """,
        (batch,)
    )

    assert conn.execute(
        """
        SELECT reason
        FROM staging.dblp_import_error
        WHERE batch_id = %s AND row_no = 1
        """,
        (batch,)
    ).fetchone()[0] == "Invalid publication year"


@pytest.mark.parametrize(
    "table",
    [
        "submission",
        "submission_version",
        "authorship",
        "review_assignment",
        "review",
        "review_score",
        "person_email"
    ]
)
def test_import_role_cannot_read_private_data(
    conn, table
):
    conn.execute("SET LOCAL ROLE app_import")

    with pytest.raises(
        psycopg.errors.InsufficientPrivilege
    ):
        conn.execute(
            f"SELECT * FROM core.{table}"
        )


def stage_batch(conn, records):
    batch = uuid.uuid4()

    conn.execute("SET LOCAL ROLE app_import")

    conn.execute(
        """
        INSERT INTO staging.dblp_import_batch (
            batch_id, source_name
        )
        VALUES (%s, 'fixture.xml')
        """,
        (batch,)
    )

    for number, record in enumerate(
        records, start=1
    ):
        conn.execute(
            """
            INSERT INTO staging.dblp_raw (
                batch_id, row_no, raw_record
            )
            VALUES (%s, %s, %s)
            """,
            (batch, number, Jsonb(record))
        )

    result = conn.execute(
        """
        SELECT *
        FROM staging.fn_t3_import_batch(%s)
        """,
        (batch,)
    ).fetchone()

    conn.execute("RESET ROLE")

    return batch, result


def test_import_idempotency(conn):
    prefix = uuid.uuid4().hex

    records = [
        {
            "key": prefix + "/paper1",
            "title": "First publication",
            "year": "2025",
            "authors": [
                prefix + "/person1",
                prefix + "/person2"
            ]
        },
        {
            "key": prefix + "/paper2",
            "title": "Second publication",
            "year": "2024",
            "authors": [
                prefix + "/person1",
                prefix + "/person3"
            ]
        }
    ]

    _, first = stage_batch(conn, records)
    _, second = stage_batch(conn, records)

    assert first == (2, 0, 0)
    assert second == (0, 2, 0)

    assert conn.execute(
        """
        SELECT count(*)
        FROM staging.dblp_person_map
        WHERE dblp_pid LIKE %s
        """,
        (prefix + "/%",)
    ).fetchone()[0] == 3

    assert conn.execute(
        """
        SELECT count(*)
        FROM core.publication_author pa
        JOIN staging.dblp_publication_map m
          USING (publication_id)
        WHERE m.dblp_key LIKE %s
        """,
        (prefix + "/%",)
    ).fetchone()[0] == 4


def test_import_rejects_invalid_records(conn):
    records = [
        {
            "key": "bad/year",
            "title": "Invalid year",
            "year": "abc",
            "authors": ["test/person"]
        },
        {
            "key": "bad/author",
            "title": "Invalid author",
            "year": "2025",
            "authors": [""]
        },
        {
            "key": "bad/title",
            "title": "",
            "year": "2025",
            "authors": ["test/person"]
        }
    ]

    batch, result = stage_batch(conn, records)

    assert result == (0, 0, 3)

    assert conn.execute(
        """
        SELECT count(*)
        FROM staging.dblp_import_error
        WHERE batch_id = %s
        """,
        (batch,)
    ).fetchone()[0] == 3

    assert conn.execute(
        """
        SELECT count(*)
        FROM staging.dblp_publication_map
        WHERE dblp_key IN (
            'bad/year',
            'bad/author',
            'bad/title'
        )
        """
    ).fetchone()[0] == 0


def test_import_pseudonyms_and_shared_authorship(conn):
    prefix = uuid.uuid4().hex

    record = {
        "key": prefix + "/paper",
        "title": "Joint publication",
        "year": "2025",
        "authors": [
            prefix + "/author1",
            prefix + "/author2",
            prefix + "/author1"
        ]
    }

    _, result = stage_batch(conn, [record])

    assert result == (1, 0, 0)

    rows = conn.execute(
        """
        SELECT p.full_name, p.password_hash
        FROM core.person p
        JOIN core.publication_author pa
          USING (person_id)
        JOIN staging.dblp_publication_map m
          USING (publication_id)
        WHERE m.dblp_key = %s
        """,
        (record["key"],)
    ).fetchall()

    assert len(rows) == 2

    assert all(
        name.startswith("DBLP Researcher ")
        and password is None
        for name, password in rows
    )


def test_interrupted_import_can_restart(conn):
    prefix = uuid.uuid4().hex

    record = {
        "key": prefix + "/paper",
        "title": "Interrupted import test",
        "year": "2025",
        "authors": [
            prefix + "/author1",
            prefix + "/author2"
        ]
    }

    with pytest.raises(
        RuntimeError,
        match="Simulated interruption"
    ):
        with conn.transaction():
            _, result = stage_batch(conn, [record])

            assert result == (1, 0, 0)

            raise RuntimeError(
                "Simulated interruption"
            )

    assert conn.execute(
        """
        SELECT count(*)
        FROM staging.dblp_publication_map
        WHERE dblp_key = %s
        """,
        (record["key"],)
    ).fetchone()[0] == 0

    _, result = stage_batch(conn, [record])
    assert result == (1, 0, 0)

    _, result = stage_batch(conn, [record])
    assert result == (0, 1, 0)


@pytest.mark.parametrize("compressed", [False, True])
def test_xml_import_pipeline(
    conn, tmp_path, compressed
):
    import gzip
    import importlib

    importer = importlib.import_module(
        "import.dblp_import"
    )

    prefix = uuid.uuid4().hex

    xml = f"""
    <dblp>
        <article key="{prefix}/paper">
            <author pid="{prefix}/person1">Author A</author>
            <author pid="{prefix}/person2">Author B</author>
            <title>Database Systems</title>
            <year>2025</year>
        </article>
        <article key="{prefix}/invalid">
            <author>Unknown identity</author>
            <title>Invalid publication</title>
            <year>2025</year>
        </article>
    </dblp>
    """

    if compressed:
        path = tmp_path / "sample.xml.gz"
        with gzip.open(path, "wb") as f:
            f.write(xml.encode("utf-8"))
    else:
        path = tmp_path / "sample.xml"
        path.write_text(xml, encoding="utf-8")

    _, first = importer.import_records(
        conn,
        importer.read_records(path, {}, 100),
        path.name
    )

    assert first == (1, 0, 1)

    _, second = importer.import_records(
        conn,
        importer.read_records(path, {}, 100),
        path.name
    )

    assert second == (0, 1, 1)

    conn.execute("RESET ROLE")
