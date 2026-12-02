-- Papers with substantial reviewer disagreement.

SELECT
    s.title,
    v.*
FROM core.v_t4_criterion_statistics v
JOIN core.submission s USING (submission_id)
JOIN core.track t ON t.track_id = s.track_id
WHERE t.conference_id = %(conference_id)s
  AND v.disagreement
ORDER BY
    v.standard_deviation DESC,
    v.submission_id,
    v.round;
