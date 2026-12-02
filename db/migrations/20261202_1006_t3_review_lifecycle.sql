-- BR-23, BR-28: preserve historical review versions
-- and identify the currently writable review round.

CREATE OR REPLACE VIEW core.v_t3_reviewer_papers AS
SELECT
    a.assignment_id,
    a.round,
    s.submission_id,
    s.title,
    s.abstract,
    t.name AS track,
    COALESCE(r.version_no, v.version_no) AS version_no,
    t.conference_id,
    (
        s.status = 'UNDER_REVIEW'
        AND a.round = (
            SELECT 1 + count(*)
            FROM core.decision d
            WHERE d.submission_id = s.submission_id
              AND d.type = 'REVISION_REQUESTED'
        )
    ) AS can_review
FROM core.review_assignment a
JOIN core.submission s
    ON s.submission_id = a.submission_id
JOIN core.track t
    ON t.track_id = s.track_id
LEFT JOIN core.review r
    ON r.assignment_id = a.assignment_id
LEFT JOIN LATERAL (
    SELECT min(d.decided_at) AS decided_at
    FROM core.decision d
    WHERE d.submission_id = s.submission_id
      AND d.round = a.round
) decision_time ON TRUE
LEFT JOIN LATERAL (
    SELECT max(sv.version_no) AS version_no
    FROM core.submission_version sv
    WHERE sv.submission_id = s.submission_id
      AND (
          decision_time.decided_at IS NULL
          OR sv.uploaded_at <= decision_time.decided_at
      )
) v ON TRUE
WHERE a.reviewer_id = core.fn_t3_current_user()
  AND a.status <> 'CANCELLED';


-- Serialize API review saves with chair decisions.
-- Only the assigned reviewer can lock this submission.

CREATE FUNCTION core.fn_t3_lock_review(
    p_assignment BIGINT
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = core, pg_temp
AS $$
BEGIN
    PERFORM 1
    FROM core.submission s
    JOIN core.review_assignment a
      ON a.submission_id = s.submission_id
    WHERE a.assignment_id = p_assignment
      AND a.reviewer_id = core.fn_t3_current_user()
      AND a.status <> 'CANCELLED'
    FOR NO KEY UPDATE OF s;
END;
$$;

REVOKE ALL ON FUNCTION
    core.fn_t3_lock_review(BIGINT) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    core.fn_t3_lock_review(BIGINT) TO app_reviewer;


-- Restrict direct reviewer-role writes to active rounds.

CREATE FUNCTION core.fn_t3_review_open(
    p_assignment BIGINT
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = core, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM core.review_assignment a
        JOIN core.submission s
          ON s.submission_id = a.submission_id
        WHERE a.assignment_id = p_assignment
          AND a.reviewer_id = core.fn_t3_current_user()
          AND a.status <> 'CANCELLED'
          AND s.status = 'UNDER_REVIEW'
          AND a.round = (
              SELECT 1 + count(*)
              FROM core.decision d
              WHERE d.submission_id = s.submission_id
                AND d.type = 'REVISION_REQUESTED'
          )
    );
$$;

REVOKE ALL ON FUNCTION
    core.fn_t3_review_open(BIGINT) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    core.fn_t3_review_open(BIGINT) TO app_reviewer;


CREATE POLICY p_t3_open_insert
ON core.review
AS RESTRICTIVE
FOR INSERT TO app_reviewer
WITH CHECK (
    core.fn_t3_review_open(assignment_id)
);

CREATE POLICY p_t3_open_update
ON core.review
AS RESTRICTIVE
FOR UPDATE TO app_reviewer
USING (
    core.fn_t3_review_open(assignment_id)
)
WITH CHECK (
    core.fn_t3_review_open(assignment_id)
);

CREATE POLICY p_t3_open_insert
ON core.review_score
AS RESTRICTIVE
FOR INSERT TO app_reviewer
WITH CHECK (
    core.fn_t3_review_open(assignment_id)
);

CREATE POLICY p_t3_open_update
ON core.review_score
AS RESTRICTIVE
FOR UPDATE TO app_reviewer
USING (
    core.fn_t3_review_open(assignment_id)
)
WITH CHECK (
    core.fn_t3_review_open(assignment_id)
);
