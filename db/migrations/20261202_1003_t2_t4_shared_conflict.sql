-- Shared conflict-of-interest rule: BR-13, BR-14, BR-24.
-- Preserve T4's parameter order and delegate to T2.

CREATE OR REPLACE FUNCTION core.fn_t4_has_conflict(
    p_person BIGINT,
    p_submission BIGINT
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
AS $$
    SELECT core.fn_t2_has_conflict(
        p_submission,
        p_person
    );
$$;
