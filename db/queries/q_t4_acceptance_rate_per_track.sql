-- T4: acceptance rate per track. A paper counts as decided when its final status is
-- ACCEPTED, CAMERA_READY (accepted) or REJECTED. WITHDRAWN and open papers are left out.
-- NULLIF makes a track without decided papers return NULL instead of a division error.
SELECT t.track_id,
       t.name                                                    AS track,
       count(*) FILTER (WHERE s.status IN ('ACCEPTED', 'CAMERA_READY'))  AS accepted,
       count(*) FILTER (WHERE s.status = 'REJECTED')                     AS rejected,
       count(*) FILTER (WHERE s.status IN ('ACCEPTED', 'CAMERA_READY', 'REJECTED')) AS decided,
       round(
           count(*) FILTER (WHERE s.status IN ('ACCEPTED', 'CAMERA_READY'))::numeric
           / NULLIF(count(*) FILTER (WHERE s.status IN ('ACCEPTED', 'CAMERA_READY', 'REJECTED')), 0),
           4)                                                        AS acceptance_rate
FROM core.track t
LEFT JOIN core.submission s ON s.track_id = t.track_id
GROUP BY t.track_id, t.name
ORDER BY t.track_id;
