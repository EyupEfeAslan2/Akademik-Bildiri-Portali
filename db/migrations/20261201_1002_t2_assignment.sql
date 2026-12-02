-- T2: Assignment validation and concurrency

-- 2. Validate assignments at database level
CREATE OR REPLACE FUNCTION core.fn_t2_validate_assignment()
RETURNS TRIGGER
LANGUAGE plpgsql
VOLATILE
AS $$
DECLARE
    v_conference_id BIGINT;
    v_policy core.conference_policy%ROWTYPE;
    v_member core.conference_member%ROWTYPE;
    v_conflict TEXT;
    v_limit INTEGER;
    v_load BIGINT;
    v_normal_count BIGINT;
BEGIN
    -- Assignment identity cannot be changed.
    -- Status updates remain possible.
    IF TG_OP = 'UPDATE' THEN
        IF ROW(
            NEW.assignment_id,
            NEW.submission_id,
            NEW.reviewer_id,
            NEW.round,
            NEW.is_additional,
            NEW.reason,
            NEW.assigned_by
        ) IS DISTINCT FROM ROW(
            OLD.assignment_id,
            OLD.submission_id,
            OLD.reviewer_id,
            OLD.round,
            OLD.is_additional,
            OLD.reason,
            OLD.assigned_by
        ) THEN
            RAISE EXCEPTION
                'Assignment identity cannot be modified';
        END IF;

        RETURN NEW;
    END IF;

    -- Lock-based counting assumes READ COMMITTED
    IF current_setting('transaction_isolation')
       NOT IN ('read committed', 'read uncommitted') THEN
        RAISE EXCEPTION
            'Assignment requires READ COMMITTED isolation';
    END IF;

    -- Resolve conference
    SELECT t.conference_id
    INTO v_conference_id
    FROM core.submission AS s
    JOIN core.track AS t
        ON t.track_id = s.track_id
    WHERE s.submission_id = NEW.submission_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Submission not found';
    END IF;

    -- Verify assigning chair and lock conference
    PERFORM core.fn_t2_require_chair(
        v_conference_id,
        NEW.assigned_by
    );

    -- IK-12: Accepted reviewer membership
    SELECT *
    INTO v_member
    FROM core.conference_member
    WHERE conference_id = v_conference_id
      AND person_id = NEW.reviewer_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Reviewer is not a conference member';
    END IF;

    IF v_member.role <> 'REVIEWER'
       OR v_member.invitation_status <> 'ACCEPTED' THEN
        RAISE EXCEPTION
            'Reviewer invitation must be accepted';
    END IF;

    -- Current conference policy
    SELECT *
    INTO v_policy
    FROM core.fn_t2_get_current_policy(
        v_conference_id
    );

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conference policy not found';
    END IF;

    -- Revision round limit
    IF NEW.round IS NULL
       OR NEW.round NOT BETWEEN
          1 AND (v_policy.max_revision_rounds + 1) THEN
        RAISE EXCEPTION 'Invalid assignment round';
    END IF;

    -- IK-13 and IK-14: Conflict detection
    v_conflict := core.fn_t2_conflict_reason(
        NEW.submission_id,
        NEW.reviewer_id
    );

    IF v_conflict IS NOT NULL THEN
        RAISE EXCEPTION
            'Conflict of interest: %', v_conflict;
    END IF;

    -- IK-15: Duplicate assignment
    IF EXISTS (
        SELECT 1
        FROM core.review_assignment
        WHERE submission_id = NEW.submission_id
          AND reviewer_id = NEW.reviewer_id
          AND round = NEW.round
    ) THEN
        RAISE EXCEPTION
            'Reviewer already assigned in this round';
    END IF;

    -- IK-29: Extra assignment requires a reason
    IF NEW.is_additional THEN
        IF NEW.reason IS NULL
           OR btrim(NEW.reason) = '' THEN
            RAISE EXCEPTION
                'Additional assignment requires a reason';
        END IF;
    ELSE
        -- IK-16: Normal reviewer limit
        SELECT COUNT(*)
        INTO v_normal_count
        FROM core.review_assignment
        WHERE submission_id = NEW.submission_id
          AND round = NEW.round
          AND is_additional = FALSE;

        IF v_normal_count >= v_policy.k THEN
            RAISE EXCEPTION
                'Normal reviewer limit K reached';
        END IF;
    END IF;

    -- IK-17: Effective reviewer workload limit
    v_limit := LEAST(
        v_policy.l,
        COALESCE(
            v_member.personal_max_load,
            v_policy.l
        )
    );

    v_load := core.fn_t2_reviewer_load(
        v_conference_id,
        NEW.reviewer_id
    );

    -- A second-round assignment to an existing
    -- submission does not add a new paper to the load.
    IF NOT EXISTS (
        SELECT 1
        FROM core.review_assignment
        WHERE submission_id = NEW.submission_id
          AND reviewer_id = NEW.reviewer_id
    ) THEN
        IF v_load >= v_limit THEN
            RAISE EXCEPTION
                'Reviewer workload limit reached: %/%',
                v_load, v_limit;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;


-- 3. Attach validation trigger
CREATE TRIGGER trg_t2_validate_assignment
BEFORE INSERT OR UPDATE
ON core.review_assignment
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_validate_assignment();


-- 4. Application-level assignment entry point
CREATE OR REPLACE FUNCTION core.fn_t2_assign_reviewer(
    p_submission_id BIGINT,
    p_reviewer_id BIGINT,
    p_assigned_by BIGINT,
    p_round INTEGER DEFAULT 1,
    p_is_additional BOOLEAN DEFAULT FALSE,
    p_reason TEXT DEFAULT NULL
)
RETURNS BIGINT
LANGUAGE plpgsql
AS $$
DECLARE
    v_assignment_id BIGINT;
BEGIN
    INSERT INTO core.review_assignment (
        submission_id,
        reviewer_id,
        round,
        is_additional,
        reason,
        assigned_by,
        status
    )
    VALUES (
        p_submission_id,
        p_reviewer_id,
        p_round,
        p_is_additional,
        p_reason,
        p_assigned_by,
        'ASSIGNED'
    )
    RETURNING assignment_id
    INTO v_assignment_id;

    RETURN v_assignment_id;
END;
$$;
