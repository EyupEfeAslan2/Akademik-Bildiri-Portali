-- T4, BR-22, BR-24, BR-25, BR-26: the chair's decision, recorded in ONE transaction.
--
-- fn_t4_record_decision runs inside the caller's transaction. Any RAISE undoes all of
-- its writes, so the decision, the status change, the notifications and the audit
-- records are saved together, or not at all.
--
-- Errors (CONSTRAINT names; the backend maps them to HTTP codes):
--   br22_submission_exists        P0002  -> 404
--   br22_chair_only               42501  -> 403  actor is not an accepted CHAIR
--   br24_conflict_of_interest     42501  -> 403  author, co-author (N years) or declared conflict
--   br22_decision_type            23514  -> 422
--   br22_policy_missing           23514  -> 409
--   br22_one_decision_per_round   23505  -> 409
--   br23_decision_status          23514  -> 409  only UNDER_REVIEW can be decided
--   br26_revision_limit           23514  -> 409
--   br22_reviews_below_k          23514  -> 422  fewer than K reviews and no justification

-- T2 has no conflict function yet, so the rule lives here (see the T4 report notes).
-- A chair is in conflict when: (1) he or she is an author, (2) co-authored a
-- publication with an author within the conference policy's N years, or
-- (3) a declared conflict exists in either direction.
CREATE FUNCTION core.fn_t4_has_conflict(p_person bigint, p_submission bigint) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM core.authorship a
                   WHERE a.submission_id = p_submission AND a.person_id = p_person)
        OR EXISTS (
            SELECT 1
            FROM core.submission s
            JOIN core.track t ON t.track_id = s.track_id
            JOIN core.conference c ON c.conference_id = t.conference_id
            LEFT JOIN LATERAL (
                SELECT p.n FROM core.conference_policy p
                WHERE p.conference_id = c.conference_id AND p.valid_from <= now()
                ORDER BY p.valid_from DESC
                LIMIT 1) pol ON true
            JOIN core.authorship a ON a.submission_id = s.submission_id
                                  AND a.person_id <> p_person
            JOIN core.publication_author me ON me.person_id = p_person
            JOIN core.publication_author them ON them.publication_id = me.publication_id
                                             AND them.person_id = a.person_id
            JOIN core.publication pub ON pub.publication_id = me.publication_id
            WHERE s.submission_id = p_submission
              AND pub.year >= c.year - coalesce(pol.n, 3))
        OR EXISTS (
            SELECT 1 FROM core.declared_conflict d
            JOIN core.authorship a ON a.submission_id = p_submission
            WHERE (d.person_a = p_person AND d.person_b = a.person_id)
               OR (d.person_b = p_person AND d.person_a = a.person_id))
$$;

-- an accepted chair of the conference (BR-22)
CREATE FUNCTION core.fn_t4_is_chair(p_person bigint, p_conference bigint) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM core.conference_member m
                   WHERE m.conference_id = p_conference AND m.person_id = p_person
                     AND m.role = 'CHAIR' AND m.invitation_status = 'ACCEPTED')
$$;

-- The chair starts a review round: SUBMITTED or REVISED -> UNDER_REVIEW.
CREATE FUNCTION core.fn_t4_start_review(p_actor bigint, p_submission bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v_conf   bigint;
    v_status text;
BEGIN
    SELECT t.conference_id, s.status INTO v_conf, v_status
    FROM core.submission s JOIN core.track t ON t.track_id = s.track_id
    WHERE s.submission_id = p_submission FOR UPDATE OF s;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'submission % does not exist', p_submission
            USING ERRCODE = 'no_data_found', CONSTRAINT = 'br22_submission_exists';
    END IF;
    IF NOT core.fn_t4_is_chair(p_actor, v_conf) THEN
        RAISE EXCEPTION 'only an accepted chair of this conference can start a review'
            USING ERRCODE = 'insufficient_privilege', CONSTRAINT = 'br22_chair_only';
    END IF;

    UPDATE core.submission SET status = 'UNDER_REVIEW' WHERE submission_id = p_submission;
    -- the status trigger refuses the change if the status is not SUBMITTED or REVISED

    INSERT INTO core.audit_log (actor_id, action, entity_type, entity_id, old_value, new_value)
    VALUES (p_actor, 'REVIEW_STARTED', 'Submission', p_submission,
            jsonb_build_object('status', v_status), jsonb_build_object('status', 'UNDER_REVIEW'));
END $$;

-- The chair's decision. Returns the review round it was recorded for.
CREATE FUNCTION core.fn_t4_record_decision(p_actor bigint, p_submission bigint,
                                           p_type text, p_justification text) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
    v_conf          bigint;
    v_status        text;
    v_round         integer;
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

    IF v_status <> 'UNDER_REVIEW' THEN
        RAISE EXCEPTION 'submission % is %; only UNDER_REVIEW can be decided', p_submission, v_status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br23_decision_status';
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
    WHERE a.submission_id = p_submission AND a.round = v_round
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
            jsonb_build_object('status', p_type, 'decision', p_type, 'round', v_round));

    RETURN v_round;
END $$;
