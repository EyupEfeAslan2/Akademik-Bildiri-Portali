
-- T2: Audit integration
-- Business rules: IK-04, IK-25
-- Depends on T4 AuditLog table


-- 1. Audit policy changes
CREATE OR REPLACE FUNCTION core.fn_t2_audit_policy()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_old_value JSONB;
BEGIN
    SELECT to_jsonb(cp)
    INTO v_old_value
    FROM core.conference_policy AS cp
    WHERE cp.conference_id = NEW.conference_id
      AND cp.valid_from < NEW.valid_from
    ORDER BY cp.valid_from DESC
    LIMIT 1;

    -- Skip the initial policy
    IF v_old_value IS NULL THEN
        RETURN NEW;
    END IF;

    INSERT INTO core.audit_log (
        actor_id,
        action,
        entity_type,
        entity_id,
        old_value,
        new_value,
        created_at
    )
    VALUES (
        NEW.changed_by,
        'POLICY_CHANGED',
        'Conference',
        NEW.conference_id,
        v_old_value,
        to_jsonb(NEW),
        clock_timestamp()
    );

    RETURN NEW;
END;
$$;


CREATE TRIGGER trg_t2_audit_policy
AFTER INSERT
ON core.conference_policy
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_audit_policy();


-- 2. Audit deadline extensions
CREATE OR REPLACE FUNCTION core.fn_t2_audit_deadline()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_old_value JSONB;
BEGIN
    SELECT to_jsonb(td)
    INTO v_old_value
    FROM core.track_deadline AS td
    WHERE td.track_id = NEW.track_id
      AND td.deadline_type = NEW.deadline_type
      AND td.valid_from < NEW.valid_from
    ORDER BY td.valid_from DESC
    LIMIT 1;

    -- Skip initial deadline
    IF v_old_value IS NULL THEN
        RETURN NEW;
    END IF;

    INSERT INTO core.audit_log (
        actor_id,
        action,
        entity_type,
        entity_id,
        old_value,
        new_value,
        created_at
    )
    VALUES (
        NEW.changed_by,
        'DEADLINE_EXTENDED',
        'Track',
        NEW.track_id,
        v_old_value,
        to_jsonb(NEW),
        clock_timestamp()
    );

    RETURN NEW;
END;
$$;


CREATE TRIGGER trg_t2_audit_deadline
AFTER INSERT
ON core.track_deadline
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_audit_deadline();


-- IK-29: Record additional reviewer assignments.

CREATE OR REPLACE FUNCTION core.fn_t2_audit_additional_assignment()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.is_additional THEN
        INSERT INTO core.audit_log (
            actor_id,
            action,
            entity_type,
            entity_id,
            old_value,
            new_value,
            created_at
        )
        VALUES (
            NEW.assigned_by,
            'ADDITIONAL_REVIEWER_ASSIGNED',
            'Submission',
            NEW.submission_id,
            NULL,
            jsonb_build_object(
                'assignment_id', NEW.assignment_id,
                'reviewer_id', NEW.reviewer_id,
                'round', NEW.round,
                'reason', NEW.reason
            ),
            clock_timestamp()
        );
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_t2_audit_additional_assignment
AFTER INSERT ON core.review_assignment
FOR EACH ROW
EXECUTE FUNCTION core.fn_t2_audit_additional_assignment();
