-- T3, BR-18 and BR-19: blind review.
--   BR-18  reviewers never see who wrote a paper; authors never see who reviewed it
--   BR-19  a reviewer sees only the papers assigned to him or her
-- The backend runs each request as one of these roles and tells the database who
-- the user is:   SET LOCAL ROLE app_reviewer;  SET LOCAL app.user_id = '42';

-- 1. Roles (no login; created once per server, so the file can run again)
DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['app_author', 'app_reviewer', 'app_chair', 'app_import'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END $$;

GRANT USAGE ON SCHEMA core TO app_author, app_reviewer, app_chair;
GRANT USAGE ON SCHEMA staging TO app_import;

-- 2. Who is the current user? (NULL if the backend did not say)
CREATE FUNCTION core.fn_t3_current_user() RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.user_id', true), '')::bigint
$$;

-- 3. BR-18, BR-19: the reviewer's papers, without any author information
CREATE VIEW core.v_t3_reviewer_papers AS
SELECT a.assignment_id,
       a.round,
       s.submission_id,
       s.title,
       s.abstract,
       t.name AS track,
       v.version_no
FROM core.review_assignment a
JOIN core.submission s ON s.submission_id = a.submission_id
JOIN core.track t ON t.track_id = s.track_id
LEFT JOIN LATERAL (
    SELECT max(sv.version_no) AS version_no
    FROM core.submission_version sv
    WHERE sv.submission_id = s.submission_id
) v ON true
WHERE a.reviewer_id = core.fn_t3_current_user()
  AND a.status <> 'CANCELLED';

GRANT SELECT ON core.v_t3_reviewer_papers TO app_reviewer;

-- 4. Reviewers write their own reviews only (row-level security)
CREATE FUNCTION core.fn_t3_is_my_assignment(p_assignment bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = core, pg_temp AS $$
    SELECT EXISTS (SELECT 1 FROM core.review_assignment
                   WHERE assignment_id = p_assignment
                     AND reviewer_id = core.fn_t3_current_user()
                     AND status <> 'CANCELLED')
$$;

GRANT SELECT ON core.criterion TO app_reviewer;
GRANT SELECT, INSERT, UPDATE ON core.review, core.review_score TO app_reviewer;

ALTER TABLE core.review ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.review_score ENABLE ROW LEVEL SECURITY;

CREATE POLICY p_t3_reviewer_own ON core.review TO app_reviewer
    USING (core.fn_t3_is_my_assignment(assignment_id))
    WITH CHECK (core.fn_t3_is_my_assignment(assignment_id));

CREATE POLICY p_t3_reviewer_own ON core.review_score TO app_reviewer
    USING (core.fn_t3_is_my_assignment(assignment_id))
    WITH CHECK (core.fn_t3_is_my_assignment(assignment_id));

-- app_author gets nothing on review_assignment, review, review_score (BR-18),
-- and app_reviewer nothing on person, person_email, authorship.