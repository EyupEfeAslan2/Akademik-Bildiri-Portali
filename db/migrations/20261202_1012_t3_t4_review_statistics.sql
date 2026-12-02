-- Round-specific review statistics for chair reports.

CREATE VIEW core.v_t4_review_summary
WITH (security_invoker = true)
AS
SELECT
    a.submission_id,
    a.round,
    count(*) AS assigned_count,
    count(r.assignment_id) AS completed_count,

    round(
        avg(r.recommendation), 2
    ) AS average_recommendation,

    round(
        avg(r.confidence), 2
    ) AS average_confidence,

    count(*) FILTER (
        WHERE r.recommendation = -2
    ) AS strong_reject,

    count(*) FILTER (
        WHERE r.recommendation = -1
    ) AS weak_reject,

    count(*) FILTER (
        WHERE r.recommendation = 0
    ) AS neutral,

    count(*) FILTER (
        WHERE r.recommendation = 1
    ) AS weak_accept,

    count(*) FILTER (
        WHERE r.recommendation = 2
    ) AS strong_accept,

    max(r.recommendation)
        - min(r.recommendation)
        AS recommendation_spread,

    COALESCE(
        max(r.recommendation)
        - min(r.recommendation) >= 3,
        false
    ) AS disagreement

FROM core.review_assignment a
LEFT JOIN core.review r
    USING (assignment_id)
WHERE a.status <> 'CANCELLED'
GROUP BY a.submission_id, a.round;


-- Per-criterion statistics without combining
-- different scoring scales.

CREATE VIEW core.v_t4_criterion_statistics
WITH (security_invoker = true)
AS
SELECT
    a.submission_id,
    a.round,
    c.criterion_id,
    c.name AS criterion_name,
    c.min_score AS scale_min,
    c.max_score AS scale_max,

    count(*) AS score_count,
    round(avg(rs.score), 2) AS average_score,
    min(rs.score) AS lowest_score,
    max(rs.score) AS highest_score,

    round(
        stddev_pop(rs.score), 2
    ) AS standard_deviation,

    COALESCE(
        count(*) >= 2
        AND (
            max(rs.score)::INTEGER
            - min(rs.score)::INTEGER
        ) * 2 >= (
            c.max_score::INTEGER
            - c.min_score::INTEGER
        ),
        false
    ) AS disagreement

FROM core.review_assignment a
JOIN core.review r
    USING (assignment_id)
JOIN core.review_score rs
    USING (assignment_id)
JOIN core.criterion c
    USING (criterion_id)
JOIN core.submission s
    USING (submission_id)
JOIN core.track t
    ON t.track_id = s.track_id

WHERE a.status <> 'CANCELLED'
  AND c.conference_id = t.conference_id

GROUP BY
    a.submission_id,
    a.round,
    c.criterion_id,
    c.name,
    c.min_score,
    c.max_score;
