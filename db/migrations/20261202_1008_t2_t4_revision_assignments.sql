-- Report 2.5: revised submissions are reviewed
-- by the same reviewers in a new round.

CREATE OR REPLACE FUNCTION core.fn_t4_start_review(
    p_actor BIGINT,
    p_submission BIGINT
)
RETURNS VOID
LANGUAGE plpgsql
AS $$
DECLARE
    v_conf BIGINT;
    v_status TEXT;
    v_assignment RECORD;
    v_copied INTEGER := 0;
BEGIN
    SELECT t.conference_id
    INTO v_conf
    FROM core.submission s
    JOIN core.track t
      ON t.track_id = s.track_id
    WHERE s.submission_id = p_submission;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Submission does not exist'
            USING ERRCODE = 'no_data_found',
                  CONSTRAINT = 'br22_submission_exists';
    END IF;

    -- Match the conference-first lock order used by T2.
    PERFORM 1
    FROM core.conference
    WHERE conference_id = v_conf
    FOR UPDATE;

    IF NOT core.fn_t4_is_chair(p_actor, v_conf) THEN
        RAISE EXCEPTION 'Only an accepted chair can start review'
            USING ERRCODE = 'insufficient_privilege',
                  CONSTRAINT = 'br22_chair_only';
    END IF;

    SELECT status
    INTO v_status
    FROM core.submission
    WHERE submission_id = p_submission
    FOR NO KEY UPDATE;

    -- Repeated requests must not create duplicate audit entries.
    IF v_status = 'UNDER_REVIEW' THEN
        RETURN;
    END IF;

    IF v_status NOT IN ('SUBMITTED', 'REVISED') THEN
        RAISE EXCEPTION 'Submission is not ready for review'
            USING ERRCODE = 'check_violation',
                  CONSTRAINT = 'br23_status_transition';
    END IF;

    IF v_status = 'REVISED' THEN

        IF NOT EXISTS (
            SELECT 1
            FROM core.decision
            WHERE submission_id = p_submission
              AND round = 1
              AND type = 'REVISION_REQUESTED'
        ) THEN
            RAISE EXCEPTION 'Revision decision is missing'
                USING ERRCODE = 'check_violation',
                      CONSTRAINT = 'br23_status_transition';
        END IF;

        -- Refuse unrelated normal second-round assignments.
        IF EXISTS (
            SELECT 1
            FROM core.review_assignment a
            WHERE a.submission_id = p_submission
              AND a.round = 2
              AND a.status <> 'CANCELLED'
              AND NOT a.is_additional
              AND NOT EXISTS (
                  SELECT 1
                  FROM core.review_assignment previous
                  WHERE previous.submission_id = a.submission_id
                    AND previous.reviewer_id = a.reviewer_id
                    AND previous.round = 1
                    AND previous.status <> 'CANCELLED'
              )
        ) THEN
            RAISE EXCEPTION
                'Second round must retain the original reviewers'
                USING ERRCODE = 'check_violation',
                      CONSTRAINT = 'br23_revision_reviewers';
        END IF;

        -- Recheck conflicts, including pre-existing assignments.
        IF EXISTS (
            SELECT 1
            FROM core.review_assignment a
            WHERE a.submission_id = p_submission
              AND a.round IN (1, 2)
              AND a.status <> 'CANCELLED'
              AND core.fn_t2_has_conflict(
                  p_submission, a.reviewer_id
              )
        ) THEN
            RAISE EXCEPTION
                'Reviewer conflict detected before second round'
                USING ERRCODE = 'check_violation',
                      CONSTRAINT = 'br14_revision_conflict';
        END IF;

        FOR v_assignment IN
            SELECT reviewer_id, is_additional, reason
            FROM core.review_assignment
            WHERE submission_id = p_submission
              AND round = 1
              AND status <> 'CANCELLED'
            ORDER BY is_additional, assignment_id
        LOOP

            IF NOT EXISTS (
                SELECT 1
                FROM core.review_assignment
                WHERE submission_id = p_submission
                  AND reviewer_id = v_assignment.reviewer_id
                  AND round = 2
            ) THEN

                PERFORM core.fn_t2_assign_reviewer(
                    p_submission,
                    v_assignment.reviewer_id,
                    p_actor,
                    2,
                    v_assignment.is_additional,
                    v_assignment.reason
                );

                v_copied := v_copied + 1;
            END IF;

        END LOOP;

    END IF;

    UPDATE core.submission
    SET status = 'UNDER_REVIEW'
    WHERE submission_id = p_submission;

    INSERT INTO core.audit_log (
        actor_id, action, entity_type,
        entity_id, old_value, new_value
    )
    VALUES (
        p_actor,
        'REVIEW_STARTED',
        'Submission',
        p_submission,
        jsonb_build_object('status', v_status),
        jsonb_build_object(
            'status', 'UNDER_REVIEW',
            'round', CASE
                WHEN v_status = 'REVISED' THEN 2
                ELSE 1
            END,
            'copied_assignments', v_copied
        )
    );
END;
$$;
