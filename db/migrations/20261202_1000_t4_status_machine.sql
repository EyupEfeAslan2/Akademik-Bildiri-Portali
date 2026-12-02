-- T4, BR-23 and BR-26: the submission status changes only along the allowed edges,
-- and a revision can be requested at most max_revision_rounds times.
--
-- Edges (Report 2.5):
--   SUBMITTED -> UNDER_REVIEW                  (chair starts the review)
--   UNDER_REVIEW -> ACCEPTED | REJECTED | REVISION_REQUESTED
--   REVISION_REQUESTED -> REVISED              (T1 upload of the revised version)
--   REVISED -> UNDER_REVIEW                    (chair starts the second review round)
--   ACCEPTED -> CAMERA_READY                   (T1 upload of the final version)
--   SUBMITTED / UNDER_REVIEW / REVISION_REQUESTED / REVISED -> WITHDRAWN  (before the final decision)
-- REJECTED, WITHDRAWN and CAMERA_READY are final.

INSERT INTO core.status_transition (from_status, to_status) VALUES
    ('SUBMITTED', 'UNDER_REVIEW'),
    ('SUBMITTED', 'WITHDRAWN'),
    ('UNDER_REVIEW', 'ACCEPTED'),
    ('UNDER_REVIEW', 'REJECTED'),
    ('UNDER_REVIEW', 'REVISION_REQUESTED'),
    ('UNDER_REVIEW', 'WITHDRAWN'),
    ('REVISION_REQUESTED', 'REVISED'),
    ('REVISION_REQUESTED', 'WITHDRAWN'),
    ('REVISED', 'UNDER_REVIEW'),
    ('REVISED', 'WITHDRAWN'),
    ('ACCEPTED', 'CAMERA_READY');

-- the conference's active policy value (latest valid_from <= now()), default 1
CREATE FUNCTION core.fn_t4_max_revisions(p_submission bigint) RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT coalesce((
        SELECT p.max_revision_rounds
        FROM core.submission s
        JOIN core.track t ON t.track_id = s.track_id
        JOIN core.conference_policy p ON p.conference_id = t.conference_id
        WHERE s.submission_id = p_submission AND p.valid_from <= now()
        ORDER BY p.valid_from DESC
        LIMIT 1), 1)
$$;

CREATE FUNCTION core.fn_t4_check_status() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM core.status_transition
                   WHERE from_status = OLD.status AND to_status = NEW.status) THEN
        RAISE EXCEPTION 'a submission cannot change from % to %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br23_status_transition';
    END IF;

    -- every revision request is a recorded decision (core.decision)
    IF NEW.status = 'REVISION_REQUESTED'
       AND (SELECT count(*) FROM core.decision d
            WHERE d.submission_id = NEW.submission_id AND d.type = 'REVISION_REQUESTED')
           >= core.fn_t4_max_revisions(NEW.submission_id) THEN
        RAISE EXCEPTION 'submission %: no further revision can be requested', NEW.submission_id
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br26_revision_limit';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_t4_submission_status
    BEFORE UPDATE OF status ON core.submission
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION core.fn_t4_check_status();

CREATE INDEX idx_t4_decision_type ON core.decision (submission_id, type);
CREATE INDEX idx_t4_notification_person ON core.notification (person_id, created_at);
CREATE INDEX idx_t4_audit_entity ON core.audit_log (entity_type, entity_id);
