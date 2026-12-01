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