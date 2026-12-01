# Test Results

One row per test. These rows go into the final report.
Result is Pass or Fail; if Fail, note what you fixed and run it again.

| Member  | Test           | Rule  | Case                  | Expected          | Actual                           | Result | Date   |
| ------- | -------------- | ----- | --------------------- | ----------------- | -------------------------------- | ------ | ------ |
| Example | Shares 60 + 30 | BR-03 | Two authors, total 90 | Refused at commit | Refused: "total 90; must be 100" | Pass   | 27 Nov |
| Eyup | No track / unknown track | BR-01 | track_id empty or 999999 | Refused | Refused: NOT NULL; foreign key submission_track_id_fkey | Pass | 28 Nov |
| Eyup | Corresponding author | BR-02 | Not one of the authors | Refused at commit | Refused: fk_t1_corresponding_author | Pass | 28 Nov |
| Eyup | Shares 60 + 30 | BR-03 | Two authors, total 90 | Refused at commit | Refused: "total 90.00; must be 100" | Pass | 28 Nov |
| Eyup | Share 0 | BR-03 | Shares 100 and 0 | Refused | Refused: authorship_contribution_share_check | Pass | 28 Nov |
| Eyup | Shares 60 + 40 | BR-03 | Two authors, total 100 | Accepted | Accepted | Pass | 28 Nov |
| Eyup | Late submission | BR-04 | Deadline passed, then extended | Refused, then accepted | Refused (br04_deadline); accepted after new deadline row | Pass | 28 Nov |
| Eyup | Grace period | BR-04 | 10 min grace, 5 and 15 min late | Accepted / refused | Accepted / refused | Pass | 28 Nov |
| Eyup | Same request x3 | BR-05 | One request key, three times (also at once, via API) | One submission | One submission; API answers 201, 200, 200 | Pass | 28 Nov |
| Eyup | Crash while submitting | BR-06 | Connection killed before commit | Nothing saved | No submission, authors or file | Pass | 28 Nov |
| Eyup | Same PDF twice | BR-07 | Same hash, same conference (also at the same moment) | Refused | Refused: br07_unique_pdf; other conference accepted | Pass | 28 Nov |
| Eyup | Author added late | BR-08 | Insert author after deadline | Refused and recorded | 0 rows changed, warning, audit record (stand-in audit_log until T4's 007) | Pass | 28 Nov |
| Eyup | Renamed .docx | BR-09 | Zip file named paper.pdf | Refused | Refused: "Dosya bir PDF değil." | Pass | 28 Nov |
| Eyup | Too large PDF | BR-09 | Above max_pdf_mb | Refused | Refused: HTTP 413 | Pass | 28 Nov |
| Eyup | PDF metadata | BR-09 | Author name in Info and XMP | Removed | Not found in stored file | Pass | 28 Nov |
| Eyup | Second primary email | BR-10 | Two primary emails | Refused | Refused: idx_t1_one_primary_email | Pass | 28 Nov |
| Eyup | Used email | BR-10 | Email of another person | Refused | Refused: person_email_pkey | Pass | 28 Nov |
| Eyup | Duplicate ORCID | BR-11 | Same ORCID twice | Refused | Refused: person_orcid_key | Pass | 28 Nov |
| Eyup | Late revised version | BR-27 | Revision deadline passed or missing | Refused | Refused: br27_revision_deadline | Pass | 28 Nov |
| Eyup | Change old version | BR-28 | UPDATE / DELETE / TRUNCATE | Refused | Refused: br28_immutable | Pass | 28 Nov |
| Sidney | Score outside range | BR-20 | Scores 0, 6, -1 for a 1–5 criterion | Refused | Refused: br20_score_range "score 6 is outside 1 to 5" | Pass | 30 Nov |
| Sidney | Score inside range | BR-20 | Scores 1, 3, 5 (limits included) | Accepted | Accepted | Pass | 30 Nov |
| Sidney | Score changed to outside | BR-20 | UPDATE score to 9 | Refused | Refused: br20_score_range | Pass | 30 Nov |
| Sidney | Review on time | BR-21 | Review before the REVIEW deadline | ON_TIME | ON_TIME | Pass | 30 Nov |
| Sidney | Late review | BR-21 | Review after the deadline | Accepted, flagged LATE | Saved; LATE | Pass | 30 Nov |
| Sidney | Missing review | BR-21 | No review, deadline ahead / passed | PENDING / OVERDUE | PENDING / OVERDUE | Pass | 30 Nov |
| Sidney | Deadline extended | BR-21 | Late review, then deadline extended | LATE, then ON_TIME | LATE, then ON_TIME | Pass | 30 Nov |
| Sidney | Cancelled assignment | BR-21 | Assignment cancelled | Not listed | Not listed | Pass | 30 Nov |
| Sidney | Reviewer sees own paper | BR-19 | Reviewer opens his paper list | Only his assigned paper | Only his assigned paper | Pass | 30 Nov |
| Sidney | Other reviewer | BR-19 | Another reviewer opens the list | Paper not shown | 0 rows | Pass | 30 Nov |
| Sidney | No author columns | BR-18 | Columns of the reviewer's view | No author/person/name/email | None found | Pass | 30 Nov |
| Sidney | Reviewer reads author data | BR-18 | SELECT person, person_email, authorship as reviewer | Refused | Refused: permission denied | Pass | 30 Nov |
| Sidney | Author reads reviews | BR-18 | SELECT assignments, reviews, scores as author | Refused | Refused: permission denied | Pass | 30 Nov |
| Sidney | Reviewer writes own review | BR-19 | Review + score for own assignment | Accepted | Accepted | Pass | 30 Nov |
| Sidney | Review for someone else | BR-19 | Another reviewer writes it | Refused | Refused: row-level security policy | Pass | 30 Nov |
| Sidney | Read others' reviews | BR-19 | Another reviewer reads reviews | 0 rows | 0 rows | Pass | 30 Nov |
| Sidney | Login required | BR-19 | Paper list without logging in | Refused | HTTP 401 | Pass | 30 Nov |
| Sidney | Reviewer's list (API) | BR-18, BR-19 | Reviewer opens list and form | Own paper, no author name | Own paper; "Secret Author" never sent | Pass | 30 Nov |
| Sidney | Other reviewer (API) | BR-19 | List, open, save someone else's paper | Not listed; refused | Not listed; HTTP 404 | Pass | 30 Nov |
| Sidney | Save and change review | — | Save, then change scores | Saved; new scores shown | Saved; new scores shown | Pass | 30 Nov |
| Sidney | Score 6 via the form | BR-20 | Score outside 1–5 | Refused, nothing saved | HTTP 409 "aralığının dışında"; nothing saved | Pass | 30 Nov |
| Sidney | Missing score | — | One criterion left empty | Refused | HTTP 422 | Pass | 30 Nov |
| Selim | Allowed status edges | BR-23 | 11 edges, e.g. UNDER_REVIEW → ACCEPTED, REVISED → UNDER_REVIEW | Accepted | Accepted (11 parametrized cases) | Pass | 2 Dec |
| Selim | Invalid status edges | BR-23 | SUBMITTED → ACCEPTED, REJECTED → ACCEPTED, ACCEPTED → REJECTED, WITHDRAWN → UNDER_REVIEW, etc. | Refused: br23_status_transition | Refused (10 cases) | Pass | 2 Dec |
| Selim | Second revision | BR-26 | Revision requested again after one revision (trigger, and decision in round 2) | Refused: br26_revision_limit | Refused; decision row count unchanged | Pass | 2 Dec |
| Selim | Revision with policy 0 | BR-26 | max_revision_rounds = 0 | Refused | Refused: br26_revision_limit | Pass | 2 Dec |
| Selim | Audit UPDATE / DELETE / TRUNCATE | BR-25 | Change an audit row | Refused: br25_audit_append_only | Refused; row kept | Pass | 2 Dec |
| Selim | Decision with K reviews | BR-22 | 3 completed reviews, K = 3, chair accepts | Decision, status, notifications, audit saved together | Decision 1, status ACCEPTED, 2 notifications, DECISION_RECORDED | Pass | 2 Dec |
| Selim | Fewer than K, no justification | BR-22 | 1–2 reviews, K = 3; blank justification | Refused: br22_reviews_below_k | Refused (422 over API); nothing saved | Pass | 2 Dec |
| Selim | Fewer than K, with justification | BR-22 | 2 reviews, K = 3, justification given | Accepted, exception recorded | Accepted; DECISION_BELOW_K_REVIEWS written | Pass | 2 Dec |
| Selim | Reviews of other rounds | BR-22 | Round 1 reviews done, round 2 open | Round 2 counts; refused | Refused: br22_reviews_below_k | Pass | 2 Dec |
| Selim | Non-chair decides | BR-22 | Reviewer, stranger, invited-but-not-accepted chair | Refused: br22_chair_only (403) | Refused (403) | Pass | 2 Dec |
| Selim | Chair is an author | BR-24 | Chair in the author list | Refused: br24_conflict_of_interest | Refused (403) | Pass | 2 Dec |
| Selim | Declared conflict | BR-24 | declared_conflict, either direction | Refused | Refused: br24_conflict_of_interest | Pass | 2 Dec |
| Selim | Co-authorship | BR-24 | Joint paper in 2026 and 2024 (N = 3) / in 2010 | Conflict / no conflict | Conflict / no conflict | Pass | 2 Dec |
| Selim | Decision twice in a round | BR-22 | Second decision in round 1 | Refused: br22_one_decision_per_round (409) | Refused (409) | Pass | 2 Dec |
| Selim | Decision on SUBMITTED paper | BR-23 | Paper not under review | Refused: br23_decision_status | Refused (409) | Pass | 2 Dec |
| Selim | Accept in round 2 | BR-22, BR-26 | Revision in round 1, then accept in round 2 | Accepted, round 2 | Accepted, round 2 | Pass | 2 Dec |
| Selim | Start review | BR-22 | Chair starts review; stranger tries | Chair: UNDER_REVIEW + audit; stranger refused | As expected | Pass | 2 Dec |
| Selim | Notifications and audit (API) | BR-22, BR-25 | Author reads notifications; stranger reads audit log | Notification received; stranger sees nothing | As expected | Pass | 2 Dec |
| Selim | Acceptance rate per track | — | 1 accepted, 1 rejected, 1 open; empty track | 0.5; NULL for empty track (NULLIF) | 0.5; NULL | Pass | 2 Dec |
| Selim | Author timeline | — | Revision in round 1, accept in round 2 | Two rows, one per round | Two rows | Pass | 2 Dec |
| Selim | Two decisions at once | BR-22 | Two connections decide the same paper together (3 runs) | One wins, one refused: br22_one_decision_per_round | One decision, 2 notifications | Pass | 2 Dec |
| Selim | Early "round 2" assignment | BR-22 | Extra reviewer numbered round 2 during round 1 | Decision still round 1 | Round 1 | Pass | 2 Dec |
| Selim | Withdraw a revised paper | BR-23 | Author withdraws from REVISED (API) | Accepted | HTTP 200, WITHDRAWN | Pass | 2 Dec |