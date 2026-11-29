
-- T2: Conference policy and deadline management


-- 1. Verify chair membership and lock conference
CREATE OR REPLACE FUNCTION core.fn_t2_require_chair(
    p_conference_id BIGINT,
    p_actor_id BIGINT
)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM 1
    FROM core.conference
    WHERE conference_id = p_conference_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conference not found';
    END IF;

    PERFORM 1
    FROM core.conference_member
    WHERE conference_id = p_conference_id
      AND person_id = p_actor_id
      AND role = 'CHAIR'
      AND invitation_status = 'ACCEPTED'
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Only an accepted chair can perform this operation';
    END IF;
END;
$$;


-- 2. Retrieve the latest effective policy
CREATE OR REPLACE FUNCTION core.fn_t2_get_current_policy(
    p_conference_id BIGINT
)
RETURNS SETOF core.conference_policy
LANGUAGE SQL
VOLATILE
AS $$
    SELECT cp.*
    FROM core.conference_policy AS cp
    WHERE cp.conference_id = p_conference_id
      AND cp.valid_from <= clock_timestamp()
    ORDER BY cp.valid_from DESC
    LIMIT 1;
$$;



-- 3. Update policy without overwriting history
CREATE OR REPLACE FUNCTION core.fn_t2_update_policy(
    p_conference_id BIGINT,
    p_changed_by BIGINT,
    p_k INTEGER,
    p_l INTEGER,
    p_n INTEGER,
    p_max_revision_rounds INTEGER,
    p_grace_minutes INTEGER DEFAULT NULL,
    p_max_pdf_mb INTEGER DEFAULT NULL
)
RETURNS TIMESTAMPTZ
LANGUAGE plpgsql
AS $$
DECLARE
    v_valid_from TIMESTAMPTZ;
    v_current core.conference_policy%ROWTYPE;
    v_grace INTEGER;
    v_pdf INTEGER;
BEGIN
    PERFORM core.fn_t2_require_chair(
        p_conference_id,
        p_changed_by
    );

    SELECT *
    INTO v_current
    FROM core.fn_t2_get_current_policy(
        p_conference_id
    );

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Policy not found';
    END IF;

    v_grace := COALESCE(
        p_grace_minutes,
        v_current.grace_minutes
    );

    v_pdf := COALESCE(
        p_max_pdf_mb,
        v_current.max_pdf_mb
    );

    IF p_k IS NULL OR p_k <= 0 THEN
        RAISE EXCEPTION 'K must be greater than zero';
    END IF;

    IF p_l IS NULL OR p_l <= 0 THEN
        RAISE EXCEPTION 'L must be greater than zero';
    END IF;

    IF p_n IS NULL OR p_n < 0 THEN
        RAISE EXCEPTION 'N cannot be negative';
    END IF;

    IF p_max_revision_rounds IS NULL
       OR p_max_revision_rounds NOT BETWEEN 0 AND 1 THEN
        RAISE EXCEPTION 'Invalid revision limit';
    END IF;

    IF v_grace < 0 THEN
        RAISE EXCEPTION 'Grace period cannot be negative';
    END IF;

    IF v_pdf <= 0 THEN
        RAISE EXCEPTION 'PDF limit must be positive';
    END IF;

    v_valid_from := clock_timestamp();

    INSERT INTO core.conference_policy (
        conference_id,
        valid_from,
        k,
        l,
        n,
        max_revision_rounds,
        grace_minutes,
        max_pdf_mb,
        changed_by
    )
    VALUES (
        p_conference_id,
        v_valid_from,
        p_k,
        p_l,
        p_n,
        p_max_revision_rounds,
        v_grace,
        v_pdf,
        p_changed_by
    );

    RETURN v_valid_from;
END;
$$;


-- 4. Retrieve current deadline
CREATE OR REPLACE FUNCTION core.fn_t2_get_current_deadline(
    p_track_id BIGINT,
    p_deadline_type TEXT
)
RETURNS TIMESTAMPTZ
LANGUAGE SQL
VOLATILE
AS $$
    SELECT td.due_at
    FROM core.track_deadline AS td
    WHERE td.track_id = p_track_id
      AND td.deadline_type = p_deadline_type
      AND td.valid_from <= clock_timestamp()
    ORDER BY td.valid_from DESC
    LIMIT 1;
$$;


-- 5. Create or extend a deadline
CREATE OR REPLACE FUNCTION core.fn_t2_set_deadline(
    p_track_id BIGINT,
    p_deadline_type TEXT,
    p_new_due_at TIMESTAMPTZ,
    p_changed_by BIGINT
)
RETURNS TIMESTAMPTZ
LANGUAGE plpgsql
AS $$
DECLARE
    v_conference_id BIGINT;
    v_old_due_at TIMESTAMPTZ;
    v_valid_from TIMESTAMPTZ;
BEGIN
    SELECT conference_id
    INTO v_conference_id
    FROM core.track
    WHERE track_id = p_track_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Track not found';
    END IF;

    PERFORM core.fn_t2_require_chair(
        v_conference_id,
        p_changed_by
    );

    IF p_deadline_type IS NULL
       OR p_deadline_type NOT IN (
           'SUBMISSION',
           'REVIEW',
           'REVISION',
           'CAMERA_READY'
       ) THEN
        RAISE EXCEPTION 'Invalid deadline type';
    END IF;

    IF p_new_due_at IS NULL
       OR p_new_due_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'Deadline must be in the future';
    END IF;

    v_old_due_at := core.fn_t2_get_current_deadline(
        p_track_id,
        p_deadline_type
    );

    IF v_old_due_at IS NOT NULL
       AND p_new_due_at <= v_old_due_at THEN
        RAISE EXCEPTION
            'New deadline must be later than current deadline';
    END IF;

    v_valid_from := clock_timestamp();

    INSERT INTO core.track_deadline (
        track_id,
        deadline_type,
        valid_from,
        due_at,
        changed_by
    )
    VALUES (
        p_track_id,
        p_deadline_type,
        v_valid_from,
        p_new_due_at,
        p_changed_by
    );

    RETURN v_valid_from;
END;
$$;


-- 6. Prevent modification of historical records
CREATE OR REPLACE FUNCTION core.fn_t2_protect_history()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION
        'Historical records cannot be updated or deleted: %',
        TG_TABLE_NAME;

    RETURN NULL;
END;
$$;


CREATE TRIGGER trg_t2_protect_policy_history
BEFORE UPDATE OR DELETE
ON core.conference_policy
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_protect_history();


CREATE TRIGGER trg_t2_protect_deadline_history
BEFORE UPDATE OR DELETE
ON core.track_deadline
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_protect_history();


CREATE TRIGGER trg_t2_protect_policy_truncate
BEFORE TRUNCATE
ON core.conference_policy
FOR EACH STATEMENT
EXECUTE FUNCTION core.fn_t2_protect_history();

CREATE TRIGGER trg_t2_protect_deadline_truncate
BEFORE TRUNCATE
ON core.track_deadline
FOR EACH STATEMENT
EXECUTE FUNCTION core.fn_t2_protect_history();
