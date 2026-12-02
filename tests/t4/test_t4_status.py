"""BR-23 (state machine) and BR-26 (revision limit) on core.submission.status."""
import pytest

# how a fresh submission gets to each status, one allowed step at a time
PATH = {
    "SUBMITTED": [],
    "UNDER_REVIEW": ["UNDER_REVIEW"],
    "REVISION_REQUESTED": ["UNDER_REVIEW", "REVISION_REQUESTED"],
    "REVISED": ["UNDER_REVIEW", "REVISION_REQUESTED", "REVISED"],
    "ACCEPTED": ["UNDER_REVIEW", "ACCEPTED"],
    "REJECTED": ["UNDER_REVIEW", "REJECTED"],
    "CAMERA_READY": ["UNDER_REVIEW", "ACCEPTED", "CAMERA_READY"],
    "WITHDRAWN": ["WITHDRAWN"],
}


def submission_in(w, status):
    sid = w.paper()
    for step in PATH[status]:
        w.status(sid, step)
    assert w.status_of(sid) == status
    return sid


def test_edge_table_is_populated(w):
    assert w.count("SELECT count(*) FROM core.status_transition") == 11


@pytest.mark.parametrize("start, end", [
    ("SUBMITTED", "UNDER_REVIEW"),
    ("SUBMITTED", "WITHDRAWN"),
    ("UNDER_REVIEW", "ACCEPTED"),
    ("UNDER_REVIEW", "REJECTED"),
    ("UNDER_REVIEW", "REVISION_REQUESTED"),
    ("UNDER_REVIEW", "WITHDRAWN"),
    ("REVISION_REQUESTED", "REVISED"),
    ("REVISION_REQUESTED", "WITHDRAWN"),
    ("REVISED", "UNDER_REVIEW"),
    ("ACCEPTED", "CAMERA_READY"),
])
def test_allowed_transition(w, start, end):
    sid = submission_in(w, start)
    w.status(sid, end)
    assert w.status_of(sid) == end


@pytest.mark.parametrize("start, end", [
    ("SUBMITTED", "ACCEPTED"),         # no review round
    ("SUBMITTED", "REVISED"),
    ("UNDER_REVIEW", "CAMERA_READY"),  # skips the decision
    ("UNDER_REVIEW", "SUBMITTED"),     # no way back
    ("REVISION_REQUESTED", "ACCEPTED"),
    ("REJECTED", "ACCEPTED"),          # REJECTED is final
    ("WITHDRAWN", "UNDER_REVIEW"),     # WITHDRAWN is final
    ("ACCEPTED", "REJECTED"),          # no change after a decision
    ("ACCEPTED", "WITHDRAWN"),         # too late to withdraw
    ("CAMERA_READY", "WITHDRAWN"),
])
def test_refused_transition(w, start, end):
    sid = submission_in(w, start)
    with w.refused("br23_status_transition"):
        w.status(sid, end)
    assert w.status_of(sid) == start


def test_full_path_to_camera_ready(w):
    sid = submission_in(w, "CAMERA_READY")
    assert w.status_of(sid) == "CAMERA_READY"


def test_revision_is_allowed_when_none_recorded(w):
    w.conference(max_revisions=1)
    sid = submission_in(w, "UNDER_REVIEW")
    w.status(sid, "REVISION_REQUESTED")
    assert w.status_of(sid) == "REVISION_REQUESTED"


def test_second_revision_refused_by_the_trigger(w):
    w.conference(max_revisions=1)
    sid = submission_in(w, "UNDER_REVIEW")
    w.reviews(sid, 3)
    w.decide(w.chair, sid, "REVISION_REQUESTED")          # round 1: one revision used
    w.status(sid, "REVISED")
    w.status(sid, "UNDER_REVIEW")                          # second review round
    with w.refused("br26_revision_limit"):
        w.status(sid, "REVISION_REQUESTED")                # BR-26: no second revision
    assert w.status_of(sid) == "UNDER_REVIEW"


def test_no_revision_at_all_when_policy_allows_zero(w):
    w.conference(max_revisions=0)
    sid = submission_in(w, "UNDER_REVIEW")
    with w.refused("br26_revision_limit"):
        w.status(sid, "REVISION_REQUESTED")
