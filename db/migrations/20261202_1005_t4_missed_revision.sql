-- BR-27: A missed revision deadline permits a final decision.

CREATE FUNCTION core.fn_t4_revision_expired(
    p_submission BIGINT
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
AS $$
    SELECT COALESCE((
        SELECT
            core.fn_t1_due_at(s.track_id, 'REVISION') < now()
            AND EXISTS (
                SELECT 1
                FROM core.decision d
                WHERE d.submission_id = s.submission_id
                  AND d.type = 'REVISION_REQUESTED'
            )
        FROM core.submission s
        WHERE s.submission_id = p_submission
    ), FALSE);
$$;

INSERT INTO core.status_transition (
    from_status, to_status
)
VALUES
    ('REVISION_REQUESTED', 'ACCEPTED'),
    ('REVISION_REQUESTED', 'REJECTED');

CREATE OR REPLACE FUNCTION core.fn_t4_check_status() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- Final decisions while waiting for revision are
    -- allowed only after a recorded revision deadline expires.
    IF OLD.status = 'REVISION_REQUESTED'
       AND NEW.status IN ('ACCEPTED', 'REJECTED')
       AND NOT core.fn_t4_revision_expired(NEW.submission_id)
    THEN
        RAISE EXCEPTION 'the revision deadline has not expired'
            USING ERRCODE = 'check_violation',
                  CONSTRAINT = 'br23_status_transition';
    END IF;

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

CREATE OR REPLACE FUNCTION core.fn_t4_record_decision(p_actor bigint, p_submission bigint,
                                           p_type text, p_justification text) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
    v_conf          bigint;
    v_status        text;
    v_round         integer;
    v_review_round  integer;
    v_missed_revision boolean := FALSE;
    v_k             integer;
    v_reviews       integer;
    v_just          text := nullif(btrim(p_justification), '');
    v_max_revisions integer;
BEGIN
    -- 1. lock the submission: two chairs deciding at the same moment wait for each other
    SELECT t.conference_id, s.status INTO v_conf, v_status
    FROM core.submission s JOIN core.track t ON t.track_id = s.track_id
    WHERE s.submission_id = p_submission FOR UPDATE OF s;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'submission % does not exist', p_submission
            USING ERRCODE = 'no_data_found', CONSTRAINT = 'br22_submission_exists';
    END IF;

    -- 2. BR-22: the actor is an accepted chair of this conference
    IF NOT core.fn_t4_is_chair(p_actor, v_conf) THEN
        RAISE EXCEPTION 'only an accepted chair of this conference can decide'
            USING ERRCODE = 'insufficient_privilege', CONSTRAINT = 'br22_chair_only';
    END IF;

    -- 3. BR-24: no conflict of interest
    IF core.fn_t4_has_conflict(p_actor, p_submission) THEN
        RAISE EXCEPTION 'the chair has a conflict of interest with submission %', p_submission
            USING ERRCODE = 'insufficient_privilege', CONSTRAINT = 'br24_conflict_of_interest';
    END IF;

    IF p_type NOT IN ('ACCEPTED', 'REJECTED', 'REVISION_REQUESTED') THEN
        RAISE EXCEPTION 'unknown decision type %', p_type
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br22_decision_type';
    END IF;

    -- 4. the current review round and the active policy.
    -- Round = 1 + revisions already requested. It comes from T4's own decisions, so it
    -- does not depend on how T2 numbers its assignments (e.g. an extra reviewer added early).
    SELECT 1 + count(*) INTO v_round
    FROM core.decision d
    WHERE d.submission_id = p_submission AND d.type = 'REVISION_REQUESTED';

    IF EXISTS (SELECT 1 FROM core.decision d
               WHERE d.submission_id = p_submission AND d.round = v_round) THEN
        RAISE EXCEPTION 'submission % already has a decision in round %', p_submission, v_round
            USING ERRCODE = 'unique_violation', CONSTRAINT = 'br22_one_decision_per_round';
    END IF;

    v_review_round := v_round;

    IF v_status = 'REVISION_REQUESTED'
       AND p_type IN ('ACCEPTED', 'REJECTED')
       AND core.fn_t4_revision_expired(p_submission)
    THEN
        v_missed_revision := TRUE;
        v_review_round := v_round - 1;

    ELSIF v_status <> 'UNDER_REVIEW' THEN
        RAISE EXCEPTION 'submission % is not ready for a decision', p_submission
            USING ERRCODE = 'check_violation',
                  CONSTRAINT = 'br23_decision_status';
    END IF;

    SELECT p.k, p.max_revision_rounds INTO v_k, v_max_revisions
    FROM core.conference_policy p
    WHERE p.conference_id = v_conf AND p.valid_from <= now()
    ORDER BY p.valid_from DESC
    LIMIT 1;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'conference % has no policy', v_conf
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br22_policy_missing';
    END IF;

    -- 5. BR-26: a revision can be requested only as often as the policy allows
    IF p_type = 'REVISION_REQUESTED'
       AND (SELECT count(*) FROM core.decision d
            WHERE d.submission_id = p_submission AND d.type = 'REVISION_REQUESTED')
           >= v_max_revisions THEN
        RAISE EXCEPTION 'submission %: no further revision can be requested', p_submission
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br26_revision_limit';
    END IF;

    -- 6. BR-22: K completed reviews in this round, or a written justification
    SELECT count(*) INTO v_reviews
    FROM core.review r
    JOIN core.review_assignment a ON a.assignment_id = r.assignment_id
    WHERE a.submission_id = p_submission AND a.round = v_review_round
      AND a.status <> 'CANCELLED' AND r.submitted_at IS NOT NULL;

    IF v_reviews < v_k AND v_just IS NULL THEN
        RAISE EXCEPTION 'only % of % completed reviews; a justification is required',
            v_reviews, v_k
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br22_reviews_below_k';
    END IF;

    -- 7. the writes: status, decision, notifications, audit (all or nothing)
    UPDATE core.submission SET status = p_type WHERE submission_id = p_submission;
    -- (the status trigger checks the edge UNDER_REVIEW -> p_type)

    INSERT INTO core.decision (submission_id, round, type, decided_by, justification)
    VALUES (p_submission, v_round, p_type, p_actor, v_just);

    INSERT INTO core.notification (person_id, type, entity_type, entity_id)
    SELECT DISTINCT a.person_id, 'DECISION', 'Submission', p_submission
    FROM core.authorship a
    WHERE a.submission_id = p_submission;

    IF v_reviews < v_k THEN
        INSERT INTO core.audit_log (actor_id, action, entity_type, entity_id, old_value, new_value)
        VALUES (p_actor, 'DECISION_BELOW_K_REVIEWS', 'Submission', p_submission, NULL,
                jsonb_build_object('round', v_round, 'completed_reviews', v_reviews,
                                   'k', v_k, 'justification', v_just));
    END IF;

    INSERT INTO core.audit_log (actor_id, action, entity_type, entity_id, old_value, new_value)
    VALUES (p_actor, 'DECISION_RECORDED', 'Submission', p_submission,
            jsonb_build_object('status', v_status),
            jsonb_build_object(
                    'status', p_type,
                    'decision', p_type,
                    'round', v_round,
                    'review_round_used', v_review_round,
                    'revision_deadline_missed', v_missed_revision
                ));

    RETURN v_round;
END $$;
