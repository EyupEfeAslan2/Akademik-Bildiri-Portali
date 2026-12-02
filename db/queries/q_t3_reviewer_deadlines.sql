-- Only the authenticated reviewer's own assignments.

SELECT
    p.assignment_id,
    p.submission_id,
    p.title,
    p.round,
    p.version_no,
    p.can_review,
    v.due_at,
    v.submitted_at,
    v.review_status
FROM core.v_t3_reviewer_papers p
JOIN core.v_t3_review_status v
    USING (assignment_id)
ORDER BY
    v.due_at NULLS LAST,
    p.assignment_id;
