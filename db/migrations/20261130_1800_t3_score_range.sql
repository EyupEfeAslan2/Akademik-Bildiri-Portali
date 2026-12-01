-- T3, BR-20: a score must be within its criterion's range (min_score..max_score).

CREATE FUNCTION core.fn_t3_score_range() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    lo smallint;
    hi smallint;
BEGIN
    SELECT min_score, max_score INTO lo, hi
    FROM core.criterion
    WHERE criterion_id = NEW.criterion_id;

    IF NEW.score < lo OR NEW.score > hi THEN
        RAISE EXCEPTION 'score % is outside % to %', NEW.score, lo, hi
            USING ERRCODE = 'check_violation', CONSTRAINT = 'br20_score_range';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_t3_score_range
BEFORE INSERT OR UPDATE ON core.review_score
FOR EACH ROW EXECUTE FUNCTION core.fn_t3_score_range();