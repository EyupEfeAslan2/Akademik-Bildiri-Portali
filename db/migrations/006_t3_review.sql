CREATE TABLE core.review (
    assignment_id bigint PRIMARY KEY REFERENCES core.review_assignment,
    version_no smallint NOT NULL,
    recommendation smallint NOT NULL CHECK (recommendation BETWEEN -2 AND 2),
    confidence smallint NOT NULL CHECK (confidence BETWEEN 1 AND 5),
    submitted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core.review_score (
    assignment_id bigint NOT NULL REFERENCES core.review,
    criterion_id bigint NOT NULL REFERENCES core.criterion,
    score smallint NOT NULL,
    PRIMARY KEY (assignment_id, criterion_id)
);