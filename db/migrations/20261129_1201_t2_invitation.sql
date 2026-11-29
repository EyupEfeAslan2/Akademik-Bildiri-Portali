
-- T2: Conference invitations
-- Business rule: IK-12

-- 1. Generate the hash of an invitation token
CREATE OR REPLACE FUNCTION core.fn_t2_token_hash(
    p_token TEXT
)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE STRICT
AS $$
    SELECT encode(
        sha256(convert_to(p_token, 'UTF8')),
        'hex'
    );
$$;


-- 2. Invite a reviewer or co-chair
CREATE OR REPLACE FUNCTION core.fn_t2_invite_member(
    p_conference_id BIGINT,
    p_person_id BIGINT,
    p_invited_by BIGINT,
    p_role TEXT DEFAULT 'REVIEWER',
    p_valid_hours INTEGER DEFAULT 72
)
RETURNS TEXT
LANGUAGE plpgsql
AS $$
DECLARE
    v_token TEXT;
    v_now TIMESTAMPTZ;
BEGIN
    PERFORM core.fn_t2_require_chair(
        p_conference_id,
        p_invited_by
    );

    IF p_role IS NULL
       OR p_role NOT IN ('CHAIR', 'REVIEWER') THEN
        RAISE EXCEPTION 'Invalid conference role';
    END IF;

    IF p_valid_hours IS NULL
       OR p_valid_hours NOT BETWEEN 1 AND 720 THEN
        RAISE EXCEPTION 'Invalid invitation lifetime';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM core.person
        WHERE person_id = p_person_id
    ) THEN
        RAISE EXCEPTION 'Person not found';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM core.conference_member
        WHERE conference_id = p_conference_id
          AND person_id = p_person_id
    ) THEN
        RAISE EXCEPTION
            'Person already has a conference membership';
    END IF;

    -- Generate a random, high-entropy token
    v_token := gen_random_uuid()::TEXT
               || gen_random_uuid()::TEXT;

    v_now := clock_timestamp();

    INSERT INTO core.conference_member (
        conference_id,
        person_id,
        role,
        invitation_status,
        invite_token_hash,
        token_expires_at,
        invited_at
    )
    VALUES (
        p_conference_id,
        p_person_id,
        p_role,
        'INVITED',
        core.fn_t2_token_hash(v_token),
        v_now + make_interval(hours => p_valid_hours),
        v_now
    );

    -- Return the raw token to the application only
    RETURN v_token;
END;
$$;


-- 3. Accept or decline an invitation
CREATE OR REPLACE FUNCTION core.fn_t2_respond_invitation(
    p_conference_id BIGINT,
    p_person_id BIGINT,
    p_token TEXT,
    p_accept BOOLEAN
)
RETURNS TEXT
LANGUAGE plpgsql
AS $$
DECLARE
    v_member core.conference_member%ROWTYPE;
    v_status TEXT;
BEGIN
    IF p_accept IS NULL OR p_token IS NULL THEN
        RAISE EXCEPTION 'Invalid invitation response';
    END IF;

    -- Follow the same lock order as other T2 functions
    PERFORM 1
    FROM core.conference
    WHERE conference_id = p_conference_id
    FOR UPDATE;

    SELECT *
    INTO v_member
    FROM core.conference_member
    WHERE conference_id = p_conference_id
      AND person_id = p_person_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invitation not found';
    END IF;

    IF v_member.invitation_status <> 'INVITED' THEN
        RAISE EXCEPTION 'Invitation already used';
    END IF;

    IF v_member.invite_token_hash IS NULL
       OR v_member.invite_token_hash
          <> core.fn_t2_token_hash(p_token) THEN
        RAISE EXCEPTION 'Invalid invitation token';
    END IF;

    IF v_member.token_expires_at IS NULL
       OR v_member.token_expires_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'Invitation has expired';
    END IF;

    v_status := CASE
        WHEN p_accept THEN 'ACCEPTED'
        ELSE 'DECLINED'
    END;

    UPDATE core.conference_member
    SET invitation_status = v_status,
        responded_at = clock_timestamp(),
        invite_token_hash = NULL,
        token_expires_at = NULL
    WHERE conference_id = p_conference_id
      AND person_id = p_person_id;

    RETURN v_status;
END;
$$;
