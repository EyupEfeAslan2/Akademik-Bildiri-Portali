CREATE FUNCTION staging.fn_t3_import_batch(
    p_batch UUID
)
RETURNS TABLE (
    imported INTEGER,
    skipped INTEGER,
    rejected INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, staging, core, pg_temp
AS $$
DECLARE
    v_record RECORD;
    v_author JSONB;
    v_key TEXT;
    v_title TEXT;
    v_year TEXT;
    v_pid TEXT;
    v_reason TEXT;
    v_person BIGINT;
    v_publication BIGINT;
BEGIN
    imported := 0;
    skipped := 0;
    rejected := 0;

    -- Serialize concurrent imports.
    PERFORM pg_advisory_xact_lock(303, 3);

    PERFORM 1
    FROM staging.dblp_import_batch b
    WHERE b.batch_id = p_batch
      AND b.status = 'RUNNING'
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Import batch is not running';
    END IF;

    FOR v_record IN
        SELECT row_no, raw_record
        FROM staging.dblp_raw
        WHERE batch_id = p_batch
        ORDER BY row_no
    LOOP
        v_reason := NULL;

        v_key := btrim(
            v_record.raw_record->>'key'
        );

        v_title := btrim(
            v_record.raw_record->>'title'
        );

        v_year := v_record.raw_record->>'year';

        -- Validate before writing to core.
        IF jsonb_typeof(
            v_record.raw_record
        ) IS DISTINCT FROM 'object' THEN

            v_reason := 'Invalid record';

        ELSIF v_key IS NULL
           OR v_key = ''
           OR length(v_key) > 500 THEN

            v_reason := 'Invalid DBLP publication key';

        ELSIF v_title IS NULL
           OR v_title = ''
           OR length(v_title) > 2000 THEN

            v_reason := 'Invalid publication title';

        ELSIF v_year IS NULL
           OR v_year !~ '^[0-9]{4}$' THEN

            v_reason := 'Invalid publication year';

        ELSIF v_year::INTEGER NOT BETWEEN
            1000 AND
            EXTRACT(YEAR FROM CURRENT_DATE)::INTEGER + 1
        THEN

            v_reason := 'Publication year out of range';

        ELSIF jsonb_typeof(
            v_record.raw_record->'authors'
        ) IS DISTINCT FROM 'array' THEN

            v_reason := 'Invalid author list';

        ELSIF jsonb_array_length(
            v_record.raw_record->'authors'
        ) NOT BETWEEN 1 AND 1000 THEN

            v_reason := 'Invalid author count';

        ELSE
            FOR v_author IN
                SELECT value
                FROM jsonb_array_elements(
                    v_record.raw_record->'authors'
                )
            LOOP
                IF jsonb_typeof(v_author) <> 'string'
                   OR btrim(v_author #>> '{}') = ''
                   OR length(v_author #>> '{}') > 500
                THEN
                    v_reason := 'Missing or invalid DBLP PID';
                    EXIT;
                END IF;
            END LOOP;
        END IF;

        IF v_reason IS NOT NULL THEN
            INSERT INTO staging.dblp_import_error (
                batch_id, row_no, reason
            )
            VALUES (
                p_batch,
                v_record.row_no,
                v_reason
            )
            ON CONFLICT (batch_id, row_no)
            DO NOTHING;

            rejected := rejected + 1;
            CONTINUE;
        END IF;

        -- Persistent publication identity.
        IF EXISTS (
            SELECT 1
            FROM staging.dblp_publication_map
            WHERE dblp_key = v_key
        ) THEN
            skipped := skipped + 1;
            CONTINUE;
        END IF;

        INSERT INTO core.publication (
            title, year, source
        )
        VALUES (
            v_title,
            v_year::SMALLINT,
            'DBLP'
        )
        RETURNING publication_id
        INTO v_publication;

        INSERT INTO staging.dblp_publication_map (
            dblp_key, publication_id
        )
        VALUES (
            v_key, v_publication
        );

        FOR v_pid IN
            SELECT DISTINCT btrim(value)
            FROM jsonb_array_elements_text(
                v_record.raw_record->'authors'
            )
        LOOP
            SELECT person_id
            INTO v_person
            FROM staging.dblp_person_map
            WHERE dblp_pid = v_pid;

            IF NOT FOUND THEN
                INSERT INTO core.person (
                    full_name
                )
                VALUES (
                    'DBLP Researcher ' ||
                    substr(
                        encode(
                            sha256(
                                convert_to(v_pid, 'UTF8')
                            ),
                            'hex'
                        ),
                        1, 24
                    )
                )
                RETURNING person_id
                INTO v_person;

                INSERT INTO staging.dblp_person_map (
                    dblp_pid, person_id
                )
                VALUES (
                    v_pid, v_person
                );
            END IF;

            INSERT INTO core.publication_author (
                publication_id, person_id
            )
            VALUES (
                v_publication, v_person
            )
            ON CONFLICT DO NOTHING;
        END LOOP;

        imported := imported + 1;
    END LOOP;

    UPDATE staging.dblp_import_batch
    SET status = 'COMPLETED',
        finished_at = clock_timestamp()
    WHERE batch_id = p_batch;

    RETURN NEXT;
END;
$$;

REVOKE ALL
ON FUNCTION staging.fn_t3_import_batch(UUID)
FROM PUBLIC;

GRANT EXECUTE
ON FUNCTION staging.fn_t3_import_batch(UUID)
TO app_import;
