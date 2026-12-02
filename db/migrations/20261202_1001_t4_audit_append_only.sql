-- T4, BR-25: core.audit_log is append-only. Rows can be added, never changed,
-- deleted or truncated. The database refuses the attempt, even for the owner.

CREATE FUNCTION core.fn_t4_audit_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'core.audit_log is append-only: % is refused', TG_OP
        USING ERRCODE = 'check_violation', CONSTRAINT = 'br25_audit_append_only';
END $$;

CREATE TRIGGER trg_t4_audit_no_update_delete
    BEFORE UPDATE OR DELETE ON core.audit_log
    FOR EACH ROW EXECUTE FUNCTION core.fn_t4_audit_append_only();

CREATE TRIGGER trg_t4_audit_no_truncate
    BEFORE TRUNCATE ON core.audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION core.fn_t4_audit_append_only();
