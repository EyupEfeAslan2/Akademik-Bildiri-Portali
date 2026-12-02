-- Shared performance indexes validated with
-- EXPLAIN (ANALYZE, BUFFERS).
-- See db/benchmarks/results/comparison.csv.

-- T3: reverse lookup of publications by researcher.
CREATE INDEX idx_t3_publication_author_person
ON core.publication_author (person_id, publication_id);

-- T2: reviewer assignments and distinct-paper workload.
CREATE INDEX idx_t2_assignment_reviewer
ON core.review_assignment (reviewer_id, submission_id);

-- T1: submissions belonging to an author.
CREATE INDEX idx_t1_authorship_person
ON core.authorship (person_id, submission_id);
