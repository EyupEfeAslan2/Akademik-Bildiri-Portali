-- T2: Independent reporting functions

-- 1. Calculate reviewer workload
CREATE OR REPLACE FUNCTION core.fn_t2_reviewer_load(
    p_conference_id BIGINT,
    p_reviewer_id BIGINT
)
RETURNS BIGINT
LANGUAGE SQL
STABLE
AS $$
    SELECT COUNT(DISTINCT ra.submission_id)
    FROM core.review_assignment AS ra
    JOIN core.submission AS s
        ON s.submission_id = ra.submission_id
    JOIN core.track AS t
        ON t.track_id = s.track_id
    WHERE t.conference_id = p_conference_id
      AND ra.reviewer_id = p_reviewer_id;
$$;


-- QUERY 3: Reviewer workload report
CREATE OR REPLACE FUNCTION core.fn_t2_workload_report(
    p_conference_id BIGINT
)
RETURNS TABLE (
    reviewer_id BIGINT,
    full_name TEXT,
    current_load BIGINT,
    max_load INTEGER,
    remaining_capacity BIGINT
)
LANGUAGE SQL
STABLE
AS $$
    WITH loads AS (
        SELECT
            cm.person_id,
            p.full_name::TEXT AS reviewer_name,
            core.fn_t2_reviewer_load(
                cm.conference_id,
                cm.person_id
            ) AS workload,
            LEAST(
                cp.l,
                COALESCE(cm.personal_max_load, cp.l)
            ) AS load_limit
        FROM core.conference_member AS cm
        JOIN core.person AS p
            ON p.person_id = cm.person_id
        CROSS JOIN LATERAL
            core.fn_t2_get_current_policy(
                cm.conference_id
            ) AS cp
        WHERE cm.conference_id = p_conference_id
          AND cm.role = 'REVIEWER'
          AND cm.invitation_status = 'ACCEPTED'
    )
    SELECT
        person_id,
        reviewer_name,
        workload,
        load_limit,
        GREATEST(0, load_limit - workload)
    FROM loads
    ORDER BY workload DESC, person_id;
$$;


-- QUERY 4: Deadline extension history
CREATE OR REPLACE FUNCTION core.fn_t2_deadline_history(
    p_conference_id BIGINT
)
RETURNS TABLE (
    track_id BIGINT,
    track_name TEXT,
    deadline_type TEXT,
    changed_at TIMESTAMPTZ,
    old_due_at TIMESTAMPTZ,
    new_due_at TIMESTAMPTZ,
    changed_by BIGINT,
    changed_by_name TEXT
)
LANGUAGE SQL
STABLE
AS $$
    WITH history AS (
        SELECT
            td.track_id,
            t.name::TEXT AS track_name,
            td.deadline_type::TEXT,
            td.valid_from,
            LAG(td.due_at) OVER (
                PARTITION BY
                    td.track_id, td.deadline_type
                ORDER BY td.valid_from
            ) AS previous_due_at,
            td.due_at,
            td.changed_by,
            p.full_name::TEXT AS actor_name
        FROM core.track_deadline AS td
        JOIN core.track AS t
            ON t.track_id = td.track_id
        JOIN core.person AS p
            ON p.person_id = td.changed_by
        WHERE t.conference_id = p_conference_id
    )
    SELECT
        h.track_id,
        h.track_name,
        h.deadline_type,
        h.valid_from,
        h.previous_due_at,
        h.due_at,
        h.changed_by,
        h.actor_name
    FROM history AS h
    WHERE h.previous_due_at IS NOT NULL
      AND h.due_at > h.previous_due_at
    ORDER BY h.valid_from DESC;
$$;
