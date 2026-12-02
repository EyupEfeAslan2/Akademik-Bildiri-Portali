"""The T4 business queries in db/queries (acceptance rate, author timeline)."""
import pathlib

import pytest

QUERIES = pathlib.Path(__file__).resolve().parents[2] / "db" / "queries"


def query(name):
    return (QUERIES / name).read_text(encoding="utf-8-sig")


def timeline_of(w, person_id):
    # the query uses a named parameter, so the dict is passed as it is
    return w.conn.execute(query("q_t4_author_decision_timeline.sql"),
                          {"person_id": person_id}).fetchall()


def rates(w, track):
    rows = w.run(query("q_t4_acceptance_rate_per_track.sql"))
    return {r[0]: r for r in rows}[track]


def test_acceptance_rate_counts_final_decisions(w):
    w.conference()
    accepted, rejected, open_paper = w.paper(), w.paper(), w.paper()
    w.status(accepted, "UNDER_REVIEW")
    w.status(accepted, "ACCEPTED")
    w.status(rejected, "UNDER_REVIEW")
    w.status(rejected, "REJECTED")
    w.status(open_paper, "UNDER_REVIEW")
    _, name, acc, rej, decided, rate = rates(w, w.track)
    assert (name, acc, rej, decided) == ("Databases", 1, 1, 2)
    assert float(rate) == 0.5


def test_track_without_decisions_gives_null_not_an_error(w):
    w.conference()
    w.paper()  # undecided
    row = rates(w, w.track)
    assert row[2:] == (0, 0, 0, None)


def test_track_without_any_paper_gives_null(w):
    w.conference()
    assert rates(w, w.track)[2:] == (0, 0, 0, None)


def test_author_timeline_lists_each_round(w):
    w.conference(k=2, max_revisions=1)
    author = w.person("Timeline author")
    sid = w.paper([author])
    w.status(sid, "UNDER_REVIEW")
    w.reviews(sid, 2)
    w.decide(w.chair, sid, "REVISION_REQUESTED", "Please extend the evaluation")
    w.status(sid, "REVISED")
    w.start_review(w.chair, sid)
    w.reviews(sid, 2, round_no=2)
    w.decide(w.chair, sid, "ACCEPTED")

    timeline = timeline_of(w, author)
    rounds = [(row[7], row[8]) for row in timeline]  # (round, decision)
    assert rounds == [(1, "REVISION_REQUESTED"), (2, "ACCEPTED")]
    assert all(row[0] == sid and row[5] == "ACCEPTED" for row in timeline)


def test_author_without_decisions_still_appears(w):
    w.conference()
    author = w.person("Waiting author")
    sid = w.paper([author])
    timeline = timeline_of(w, author)
    assert len(timeline) == 1
    assert timeline[0][0] == sid and timeline[0][7] is None
