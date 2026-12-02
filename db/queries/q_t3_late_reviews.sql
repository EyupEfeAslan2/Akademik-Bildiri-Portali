-- Late and overdue reviews in a conference.

SELECT
    s.submission_id,
    s.title,
    v.assignment_id,
    v.reviewer_id,
    v.round,
    v.due_at,
    v.submitted_at,
    v.review_status
FROM core.v_t3_review_status v
JOIN core.submission s USING (submission_id)
JOIN core.track t ON t.track_id = s.track_id
WHERE t.conference_id = %(conference_id)s
  AND v.review_status IN ('LATE', 'OVERDUE')
ORDER BY v.due_at, v.assignment_id;
