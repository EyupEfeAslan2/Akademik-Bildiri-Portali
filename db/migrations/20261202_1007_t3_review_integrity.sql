-- BR-28: review version integrity.

CREATE FUNCTION core.fn_t3_validate_review_version()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = core, pg_temp
AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.assignment_id IS DISTINCT FROM OLD.assignment_id
           OR NEW.version_no IS DISTINCT FROM OLD.version_no
        THEN
            RAISE EXCEPTION 'Review identity and version are immutable'
                USING ERRCODE = 'check_violation',
                      CONSTRAINT = 'br28_review_version_immutable';
        END IF;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM core.review_assignment a
        JOIN core.submission_version v
          ON v.submission_id = a.submission_id
        WHERE a.assignment_id = NEW.assignment_id
          AND v.version_no = NEW.version_no
    ) THEN
        RAISE EXCEPTION 'Review version does not exist'
            USING ERRCODE = 'check_violation',
                  CONSTRAINT = 'br28_review_version_exists';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_t3_validate_review_version
BEFORE INSERT OR UPDATE ON core.review
FOR EACH ROW
EXECUTE FUNCTION core.fn_t3_validate_review_version();


-- Reviewers must use the version exposed by their assigned paper.

CREATE POLICY p_t3_correct_version
ON core.review
AS RESTRICTIVE
FOR INSERT TO app_reviewer
WITH CHECK (
    EXISTS (
        SELECT 1
        FROM core.v_t3_reviewer_papers p
        WHERE p.assignment_id = review.assignment_id
          AND p.version_no = review.version_no
    )
);


-- BR-18 and BR-19: authorized PDF access only.

CREATE FUNCTION core.fn_t3_review_file(
    p_assignment BIGINT
)
RETURNS TEXT
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = core, pg_temp
AS $$
    SELECT v.file_path
    FROM core.v_t3_reviewer_papers p
    JOIN core.submission_version v
      ON v.submission_id = p.submission_id
     AND v.version_no = p.version_no
    WHERE p.assignment_id = p_assignment;
$$;

REVOKE ALL ON FUNCTION
    core.fn_t3_review_file(BIGINT) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    core.fn_t3_review_file(BIGINT) TO app_reviewer;
