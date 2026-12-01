
-- T2: Conference management queries


-- QUERY 1: Eligible reviewers ranked by topic match
CREATE OR REPLACE FUNCTION core.fn_t2_eligible_reviewers(
    p_submission_id BIGINT,
    p_round INTEGER DEFAULT 1
)
RETURNS TABLE (
    reviewer_id BIGINT,
    full_name TEXT,
    topic_match BIGINT,
    current_load BIGINT,
    max_load INTEGER
)
LANGUAGE SQL
STABLE
AS $$
    WITH context AS (
        SELECT t.conference_id
        FROM core.submission AS s
        JOIN core.track AS t
            ON t.track_id = s.track_id
        WHERE s.submission_id = p_submission_id
    ),
    candidates AS (
        SELECT
            cm.person_id,
            p.full_name::TEXT AS reviewer_name,
            (
                SELECT COUNT(*)
                FROM core.reviewer_topic AS rt
                JOIN core.submission_topic AS st
                    ON st.topic_id = rt.topic_id
                WHERE rt.person_id = cm.person_id
                  AND st.submission_id = p_submission_id
            ) AS matches,
            core.fn_t2_reviewer_load(
                cm.conference_id,
                cm.person_id
            ) AS workload,
            LEAST(
                cp.l,
                COALESCE(cm.personal_max_load, cp.l)
            ) AS load_limit
        FROM context AS ctx
        JOIN core.conference_member AS cm
            ON cm.conference_id = ctx.conference_id
        JOIN core.person AS p
            ON p.person_id = cm.person_id
        CROSS JOIN LATERAL
            core.fn_t2_get_current_policy(
                ctx.conference_id
            ) AS cp
        WHERE p_round BETWEEN 1
              AND (cp.max_revision_rounds + 1)
          AND cm.role = 'REVIEWER'
          AND cm.invitation_status = 'ACCEPTED'
          AND NOT core.fn_t2_has_conflict(
              p_submission_id, cm.person_id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM core.review_assignment AS ra
              WHERE ra.submission_id = p_submission_id
                AND ra.reviewer_id = cm.person_id
                AND ra.round = p_round
          )
    )
    SELECT
        c.person_id,
        c.reviewer_name,
        c.matches,
        c.workload,
        c.load_limit
    FROM candidates AS c
    WHERE c.workload < c.load_limit
       OR EXISTS (
           SELECT 1
           FROM core.review_assignment AS ra
           WHERE ra.submission_id = p_submission_id
             AND ra.reviewer_id = c.person_id
       )
    ORDER BY
        c.matches DESC,
        c.workload ASC,
        c.person_id ASC;
$$;


-- QUERY 2: Submissions with fewer than K reviews
CREATE OR REPLACE FUNCTION core.fn_t2_under_reviewed(
    p_conference_id BIGINT,
    p_round INTEGER DEFAULT 1
)
RETURNS TABLE (
    submission_id BIGINT,
    title TEXT,
    completed_reviews BIGINT,
    required_reviews INTEGER,
    missing_reviews BIGINT
)
LANGUAGE SQL
STABLE
AS $$
    SELECT
        s.submission_id,
        s.title::TEXT,
        COUNT(r.assignment_id)
            FILTER (WHERE r.submitted_at IS NOT NULL),
        cp.k,
        cp.k - COUNT(r.assignment_id)
            FILTER (WHERE r.submitted_at IS NOT NULL)
    FROM core.submission AS s
    JOIN core.track AS t
        ON t.track_id = s.track_id
    CROSS JOIN LATERAL
        core.fn_t2_get_current_policy(
            t.conference_id
        ) AS cp
    LEFT JOIN core.review_assignment AS ra
        ON ra.submission_id = s.submission_id
       AND ra.round = p_round
       AND ra.status <> 'CANCELLED'
    LEFT JOIN core.review AS r
        ON r.assignment_id = ra.assignment_id
    WHERE t.conference_id = p_conference_id
      AND s.status <> 'WITHDRAWN'
    GROUP BY s.submission_id, s.title, cp.k
    HAVING COUNT(r.assignment_id)
        FILTER (WHERE r.submitted_at IS NOT NULL) < cp.k
    ORDER BY s.submission_id;
$$;
