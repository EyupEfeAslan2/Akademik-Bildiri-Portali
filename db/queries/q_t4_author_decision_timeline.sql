-- T4: submission history and decision timeline of one author (parameter: person_id).
-- One row per submission and decision round; a submission without decisions yet
-- still appears (decision columns NULL). Ordered by submission, then round.
SELECT s.submission_id,
       s.title,
       c.name                 AS conference,
       c.year,
       t.name                 AS track,
       s.status               AS current_status,
       s.created_at          AS submitted_at,
       d.round,
       d.type                 AS decision,
       d.decided_at,
       d.justification
FROM core.authorship a
JOIN core.submission s ON s.submission_id = a.submission_id
JOIN core.track t ON t.track_id = s.track_id
JOIN core.conference c ON c.conference_id = t.conference_id
LEFT JOIN core.decision d ON d.submission_id = s.submission_id
WHERE a.person_id = %(person_id)s
ORDER BY s.created_at, s.submission_id, d.round;
