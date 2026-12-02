-- Reproducible synthetic performance dataset.
-- Never execute against the application database.

DO $$
BEGIN
    IF current_database() <> 'portal_perf_20261202' THEN
        RAISE EXCEPTION 'Wrong benchmark database';
    END IF;

    IF EXISTS (SELECT 1 FROM core.person) THEN
        RAISE EXCEPTION 'Benchmark database must be empty';
    END IF;
END;
$$;

-- 1. Synthetic people

INSERT INTO core.person (full_name)
VALUES ('Perf Chair');

INSERT INTO core.person (full_name)
SELECT 'Perf Author ' || n
FROM generate_series(1, 2000) AS g(n);

INSERT INTO core.person (full_name)
SELECT 'Perf Reviewer ' || n
FROM generate_series(1, 8000) AS g(n);

CREATE TEMP TABLE perf_people
ON COMMIT DROP AS
SELECT
    person_id,
    split_part(full_name, ' ', 2) AS kind,
    split_part(full_name, ' ', 3)::integer AS n
FROM core.person
WHERE full_name <> 'Perf Chair';

-- 2. Conference, policy and track

INSERT INTO core.conference (
    name, year, created_by
)
SELECT
    'Performance Benchmark',
    EXTRACT(YEAR FROM CURRENT_DATE)::integer,
    person_id
FROM core.person
WHERE full_name = 'Perf Chair';

INSERT INTO core.conference_policy (
    conference_id, changed_by, k, l, n
)
SELECT conference_id, created_by, 3, 5, 3
FROM core.conference;

INSERT INTO core.conference_member (
    conference_id, person_id,
    role, invitation_status, responded_at
)
SELECT conference_id, created_by,
       'CHAIR', 'ACCEPTED', NOW()
FROM core.conference;

INSERT INTO core.conference_member (
    conference_id, person_id,
    role, invitation_status, responded_at
)
SELECT c.conference_id, p.person_id,
       'REVIEWER', 'ACCEPTED', NOW()
FROM core.conference c
CROSS JOIN perf_people p
WHERE p.kind = 'Reviewer';

INSERT INTO core.track (
    conference_id, name
)
SELECT conference_id, 'Databases'
FROM core.conference;

INSERT INTO core.track_deadline (
    track_id, deadline_type,
    due_at, changed_by
)
SELECT
    t.track_id,
    'SUBMISSION',
    NOW() + INTERVAL '30 days',
    c.created_by
FROM core.track t
JOIN core.conference c USING (conference_id);

INSERT INTO core.criterion (
    conference_id, name, min_score, max_score
)
SELECT c.conference_id, x.name, 1, 5
FROM core.conference c
CROSS JOIN (
    VALUES ('Originality'), ('Technical Quality')
) AS x(name);

-- 3. Publications and co-authorship relationships

INSERT INTO core.publication (
    title, year, source
)
SELECT
    'Perf Publication ' || n,
    EXTRACT(YEAR FROM CURRENT_DATE)::integer
        - mod(n, 8),
    'SYNTHETIC'
FROM generate_series(1, 50000) AS g(n);

CREATE TEMP TABLE perf_publications
ON COMMIT DROP AS
SELECT
    publication_id,
    split_part(title, ' ', 3)::integer AS n
FROM core.publication;

INSERT INTO core.publication_author (
    publication_id, person_id
)
SELECT pub.publication_id, p.person_id
FROM perf_publications pub
CROSS JOIN generate_series(0, 1) AS x(delta)
JOIN perf_people p
  ON p.kind = CASE
      WHEN mod(pub.n, 2) = 1
      THEN 'Author'
      ELSE 'Reviewer'
  END
 AND p.n = mod(
     pub.n + x.delta,
     CASE
         WHEN mod(pub.n, 2) = 1
         THEN 2000
         ELSE 8000
     END
 ) + 1;

-- 4. Submissions

INSERT INTO core.submission (
    track_id, title, abstract,
    idempotency_key, corresponding_author_id
)
SELECT
    t.track_id,
    'Perf Paper ' || p.n,
    'Synthetic paper for database performance tests.',
    gen_random_uuid(),
    p.person_id
FROM perf_people p
CROSS JOIN core.track t
WHERE p.kind = 'Author';

CREATE TEMP TABLE perf_papers
ON COMMIT DROP AS
SELECT
    submission_id,
    split_part(title, ' ', 3)::integer AS n,
    corresponding_author_id
FROM core.submission;

INSERT INTO core.authorship (
    submission_id, person_id,
    author_order, contribution_share
)
SELECT
    submission_id,
    corresponding_author_id,
    1, 100
FROM perf_papers;

INSERT INTO core.submission_version (
    submission_id, version_no,
    file_path, file_hash
)
SELECT
    submission_id,
    1,
    'synthetic-' || submission_id || '.pdf',
    encode(
        sha256(
            convert_to(
                'Perf PDF ' || submission_id,
                'UTF8'
            )
        ),
        'hex'
    )
FROM perf_papers;

-- 5. Three reviewers for each paper.
-- Existing validation triggers remain enabled.

INSERT INTO core.review_assignment (
    submission_id, reviewer_id,
    round, assigned_by, status
)
SELECT
    s.submission_id,
    p.person_id,
    1,
    c.created_by,
    'ASSIGNED'
FROM perf_papers s
CROSS JOIN generate_series(1, 3) AS g(n)
JOIN perf_people p
  ON p.kind = 'Reviewer'
 AND p.n = 3 * (s.n - 1) + g.n
CROSS JOIN core.conference c;

UPDATE core.submission
SET status = 'UNDER_REVIEW';

-- 6. Complete half of the review assignments.

INSERT INTO core.review (
    assignment_id, version_no,
    recommendation, confidence
)
SELECT
    a.assignment_id,
    1, 1, 4
FROM core.review_assignment a
JOIN perf_people p
  ON p.person_id = a.reviewer_id
WHERE mod(p.n, 2) = 0;

INSERT INTO core.review_score (
    assignment_id, criterion_id, score
)
SELECT
    r.assignment_id,
    c.criterion_id,
    4
FROM core.review r
CROSS JOIN core.criterion c;

-- 7. Add one known co-authorship conflict
-- without affecting the existing assignments.

INSERT INTO core.publication_author (
    publication_id, person_id
)
SELECT pub.publication_id, p.person_id
FROM perf_publications pub
CROSS JOIN perf_people p
WHERE pub.n = 1
  AND p.kind = 'Reviewer'
  AND p.n = 8000;
