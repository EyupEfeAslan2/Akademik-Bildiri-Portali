
-- T2: Conflict of interest detection
-- Business rules: IK-13, IK-14

CREATE OR REPLACE FUNCTION core.fn_t2_conflict_reason(
    p_submission_id BIGINT,
    p_reviewer_id BIGINT
)
RETURNS TEXT
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_conference_id BIGINT;
    v_n INTEGER;
    v_year INTEGER;
BEGIN
    -- Find the conference of the submission
    SELECT t.conference_id
    INTO v_conference_id
    FROM core.submission AS s
    JOIN core.track AS t
        ON t.track_id = s.track_id
    WHERE s.submission_id = p_submission_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Submission not found';
    END IF;

    IF p_reviewer_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM core.person
        WHERE person_id = p_reviewer_id
    ) THEN
        RAISE EXCEPTION 'Person not found';
    END IF;

    -- IK-13: Own submission
    IF EXISTS (
        SELECT 1
        FROM core.authorship AS a
        WHERE a.submission_id = p_submission_id
          AND a.person_id = p_reviewer_id
    ) THEN
        RETURN 'SELF_AUTHORSHIP';
    END IF;

    -- IK-14: Declared conflicts in both directions
    IF EXISTS (
        SELECT 1
        FROM core.authorship AS a
        JOIN core.declared_conflict AS dc
          ON (
              dc.person_a = p_reviewer_id
              AND dc.person_b = a.person_id
          )
          OR (
              dc.person_b = p_reviewer_id
              AND dc.person_a = a.person_id
          )
        WHERE a.submission_id = p_submission_id
    ) THEN
        RETURN 'DECLARED_CONFLICT';
    END IF;

    -- Get the current conflict lookback policy
    SELECT cp.n
    INTO v_n
    FROM core.fn_t2_get_current_policy(
        v_conference_id
    ) AS cp;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conference policy not found';
    END IF;

    v_year := EXTRACT(YEAR FROM CURRENT_DATE)::INTEGER;

    -- IK-14: Recent co-authorship
    IF EXISTS (
        SELECT 1
        FROM core.authorship AS a
        JOIN core.publication_author AS pa
            ON pa.person_id = a.person_id
        JOIN core.publication_author AS pr
            ON pr.publication_id = pa.publication_id
        JOIN core.publication AS p
            ON p.publication_id = pa.publication_id
        WHERE a.submission_id = p_submission_id
          AND pr.person_id = p_reviewer_id
          AND p.year BETWEEN v_year - v_n AND v_year
    ) THEN
        RETURN 'RECENT_COAUTHORSHIP';
    END IF;

    -- No conflict found
    RETURN NULL;
END;
$$;


-- Boolean wrapper for other modules
CREATE OR REPLACE FUNCTION core.fn_t2_has_conflict(
    p_submission_id BIGINT,
    p_reviewer_id BIGINT
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
AS $$
    SELECT core.fn_t2_conflict_reason(
        p_submission_id,
        p_reviewer_id
    ) IS NOT NULL;
$$;
