import json
import xml.etree.ElementTree as ET
from pathlib import Path

folder = Path(__file__).resolve().parent / "data"

data = json.loads(
    (folder / "dblp_sample.json").read_text(
        encoding="utf-8"
    )
)

hits = data["result"]["hits"].get("hit", [])

if isinstance(hits, dict):
    hits = [hits]

root = ET.Element("dblp")

ready = 0
missing_pid = 0

for hit in hits:
    info = hit["info"]

    record = ET.SubElement(
        root,
        "article",
        {"key": info.get("key", "")}
    )

    authors = info.get("authors", {}).get(
        "author", []
    )

    if not isinstance(authors, list):
        authors = [authors]

    complete = bool(authors)

    for author in authors:
        pid = (
            author.get("@pid", "")
            if isinstance(author, dict)
            else ""
        )

        # Never invent an author identity.
        ET.SubElement(
            record, "author", {"pid": pid}
        ).text = ""

        if not pid:
            complete = False

    ET.SubElement(
        record, "title"
    ).text = info.get("title", "")

    ET.SubElement(
        record, "year"
    ).text = str(info.get("year", ""))

    if complete:
        ready += 1
    else:
        missing_pid += 1

target = folder / "dblp_sample.xml"

ET.ElementTree(root).write(
    target,
    encoding="utf-8",
    xml_declaration=True
)

print("Source publications:", len(hits))
print("Complete PID records:", ready)
print("Incomplete PID records:", missing_pid)
print("XML prepared:", target)

assert ready > 0, "No publications with complete PIDs"
