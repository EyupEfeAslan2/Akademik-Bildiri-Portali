"""Import a trusted local subset of DBLP XML."""

import argparse
import gzip
import json
import sys
import uuid
import xml.etree.ElementTree as ET

from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import manage


PUBLICATION_TYPES = {
    "article",
    "inproceedings",
    "proceedings",
    "book",
    "incollection",
    "phdthesis",
    "mastersthesis"
}


def read_records(path, pid_map, limit):
    opener = (
        gzip.open
        if path.suffix == ".gz"
        else open
    )

    with opener(path, "rb") as stream:
        events = ET.iterparse(
            stream,
            events=("start", "end")
        )

        root = None
        depth = 0
        count = 0

        for event, node in events:
            if event == "start":
                depth += 1

                if root is None:
                    root = node

                continue

            if depth == 2:
                record = None

                if node.tag in PUBLICATION_TYPES:
                    title = node.find("title")

                    author_ids = []

                    for author in node.findall("author"):
                        name = "".join(
                            author.itertext()
                        ).strip()

                        pid = (
                            author.get("pid")
                            or pid_map.get(name)
                            or ""
                        )

                        author_ids.append(pid)

                    record = {
                        "key": node.get("key"),
                        "title": (
                            "".join(title.itertext())
                            if title is not None
                            else ""
                        ),
                        "year": node.findtext("year"),
                        "authors": author_ids
                    }

                root.remove(node)
                node.clear()

                if record is not None:
                    count += 1
                    yield record

                    if count >= limit:
                        return

            depth -= 1


def import_records(conn, records, source_name):
    batch = uuid.uuid4()

    conn.execute("SET LOCAL ROLE app_import")

    conn.execute(
        """
        INSERT INTO staging.dblp_import_batch (
            batch_id, source_name
        )
        VALUES (%s, %s)
        """,
        (batch, source_name)
    )

    with conn.cursor() as cur:
        with cur.copy("""
            COPY staging.dblp_raw (
                batch_id, row_no, raw_record
            ) FROM STDIN
        """) as copy:

            for row_no, record in enumerate(
                records, start=1
            ):
                copy.write_row((
                    batch,
                    row_no,
                    Jsonb(record)
                ))

    result = conn.execute(
        """
        SELECT *
        FROM staging.fn_t3_import_batch(%s)
        """,
        (batch,)
    ).fetchone()

    return batch, result


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "file", type=Path
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=1000
    )

    parser.add_argument(
        "--pid-map",
        type=Path
    )

    args = parser.parse_args()

    if args.limit <= 0:
        parser.error("--limit must be positive")

    pid_map = {}

    if args.pid_map:
        pid_map = json.loads(
            args.pid_map.read_text(
                encoding="utf-8"
            )
        )

    with psycopg.connect(manage.URL) as conn:
        database = conn.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        print("Database:", database)

        batch, result = import_records(
            conn,
            read_records(
                args.file,
                pid_map,
                args.limit
            ),
            args.file.name
        )

    print("Batch:", batch)
    print("Imported:", result[0])
    print("Skipped:", result[1])
    print("Rejected:", result[2])
    print("Import committed.")


if __name__ == "__main__":
    main()
