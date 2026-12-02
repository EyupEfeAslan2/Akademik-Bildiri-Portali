-- 007 (T4, Selim): status transitions, decisions, notifications, audit log -- Report 4.1
-- Rules (state machine, atomic decision, append-only audit) are in the 2026-12-02 files.

-- allowed edges of the submission state machine (filled by the rules file)
CREATE TABLE core.status_transition (
    from_status text NOT NULL
                CHECK (from_status IN ('SUBMITTED', 'UNDER_REVIEW', 'ACCEPTED', 'REJECTED',
                                       'REVISION_REQUESTED', 'REVISED', 'WITHDRAWN',
                                       'CAMERA_READY')),
    to_status   text NOT NULL
                CHECK (to_status IN ('SUBMITTED', 'UNDER_REVIEW', 'ACCEPTED', 'REJECTED',
                                     'REVISION_REQUESTED', 'REVISED', 'WITHDRAWN',
                                     'CAMERA_READY')),
    PRIMARY KEY (from_status, to_status)
);

-- the chair's decision for one review round of a submission (one per round)
CREATE TABLE core.decision (
    submission_id bigint NOT NULL REFERENCES core.submission (submission_id),
    round         integer NOT NULL CHECK (round > 0),
    type          text NOT NULL
                  CHECK (type IN ('ACCEPTED', 'REJECTED', 'REVISION_REQUESTED')),
    decided_by    bigint NOT NULL REFERENCES core.person (person_id),
    justification text,
    decided_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (submission_id, round)
);

-- messages for people (e.g. the authors after a decision)
CREATE TABLE core.notification (
    notification_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id       bigint NOT NULL REFERENCES core.person (person_id),
    type            text NOT NULL,
    entity_type     text NOT NULL,
    entity_id       bigint NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- who did what, with the values before and after (append-only: see the rules file)
CREATE TABLE core.audit_log (
    log_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id    bigint REFERENCES core.person (person_id),
    action      text NOT NULL,
    entity_type text NOT NULL,
    entity_id   bigint NOT NULL,
    old_value   jsonb,
    new_value   jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
