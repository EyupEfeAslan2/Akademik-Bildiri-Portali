-- T3: follow the team's setting name. The backend says who is acting with
-- app.person_id (see db/migrations/README.md), not app.user_id.
-- Also gives the reviewer's view the paper's conference (to find its criteria).

CREATE OR REPLACE FUNCTION core.fn_t3_current_user() RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.person_id', true), '')::bigint
$$;

CREATE OR REPLACE VIEW core.v_t3_reviewer_papers AS
SELECT a.assignment_id,
       a.round,
       s.submission_id,
       s.title,
       s.abstract,
       t.name AS track,
       v.version_no,
       t.conference_id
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