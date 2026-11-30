-- T3, BR-21: a late review is accepted, but flagged.
-- Each active assignment gets one status, compared with the paper's latest REVIEW deadline:
--   ON_TIME  review submitted before the deadline (or no deadline set)
--   LATE     review submitted after the deadline
--   PENDING  no review yet, deadline not passed (or no deadline set)
--   OVERDUE  no review yet, deadline passed

CREATE VIEW core.v_t3_review_status WITH (security_invoker = true) AS
SELECT a.assignment_id,
       a.submission_id,
       a.reviewer_id,
       a.round,
       d.due_at,
       r.submitted_at,
       CASE
           WHEN r.assignment_id IS NOT NULL AND (d.due_at IS NULL OR r.submitted_at <= d.due_at)
               THEN 'ON_TIME'
           WHEN r.assignment_id IS NOT NULL THEN 'LATE'
           WHEN d.due_at IS NULL OR now() <= d.due_at THEN 'PENDING'
           ELSE 'OVERDUE'
       END AS review_status
FROM core.review_assignment a
JOIN core.submission s ON s.submission_id = a.submission_id
LEFT JOIN core.review r ON r.assignment_id = a.assignment_id
LEFT JOIN LATERAL (
    SELECT td.due_at
    FROM core.track_deadline td
    WHERE td.track_id = s.track_id AND td.deadline_type = 'REVIEW'
    ORDER BY td.valid_from DESC
    LIMIT 1
) d ON true
WHERE a.status <> 'CANCELLED';