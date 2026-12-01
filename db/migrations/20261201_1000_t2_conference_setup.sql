-- T2: Atomic conference creation

CREATE OR REPLACE FUNCTION core.fn_t2_create_conference(
    p_name TEXT,
    p_year INTEGER,
    p_created_by BIGINT,
    p_tracks TEXT[],
    p_criteria JSONB
)
RETURNS BIGINT
LANGUAGE plpgsql
AS $$
DECLARE
    v_conference_id BIGINT;
BEGIN
    IF p_name IS NULL OR btrim(p_name) = '' THEN
        RAISE EXCEPTION 'Conference name cannot be empty';
    END IF;

    IF COALESCE(cardinality(p_tracks), 0) = 0 THEN
        RAISE EXCEPTION 'At least one track is required';
    END IF;

    IF EXISTS (
        SELECT 1 FROM unnest(p_tracks) AS t(name)
        WHERE name IS NULL OR btrim(name) = ''
    ) THEN
        RAISE EXCEPTION 'Track name cannot be empty';
    END IF;

    IF jsonb_typeof(p_criteria) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Criteria must be a JSON array';
    END IF;

    IF jsonb_array_length(p_criteria) = 0 THEN
        RAISE EXCEPTION 'At least one criterion is required';
    END IF;

    -- Create conference
    INSERT INTO core.conference (
        name, year, created_by
    )
    VALUES (
        btrim(p_name), p_year, p_created_by
    )
    RETURNING conference_id INTO v_conference_id;

    -- Default policies
    INSERT INTO core.conference_policy (
        conference_id, k, l, n,
        max_revision_rounds, changed_by
    )
    VALUES (
        v_conference_id, 3, 5, 3, 1, p_created_by
    );

    -- Register first chair
    INSERT INTO core.conference_member (
        conference_id, person_id, role,
        invitation_status, responded_at
    )
    VALUES (
        v_conference_id, p_created_by,
        'CHAIR', 'ACCEPTED', NOW()
    );

    -- Create tracks
    INSERT INTO core.track (
        conference_id, name
    )
    SELECT v_conference_id, btrim(t.name)
    FROM unnest(p_tracks) AS t(name);

    -- Create evaluation criteria
    INSERT INTO core.criterion (
        conference_id, name, min_score, max_score
    )
    SELECT
        v_conference_id,
        c.name,
        c.min_score,
        c.max_score
    FROM jsonb_to_recordset(p_criteria) AS c(
        name TEXT,
        min_score INTEGER,
        max_score INTEGER
    );

    RETURN v_conference_id;
END;
$$;
