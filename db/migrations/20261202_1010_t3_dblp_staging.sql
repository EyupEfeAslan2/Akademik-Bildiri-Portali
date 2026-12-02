-- T3: DBLP staging and persistent identity mapping.

CREATE TABLE staging.dblp_import_batch (
    batch_id UUID PRIMARY KEY,
    source_name TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'RUNNING'
        CHECK (
            status IN (
                'RUNNING', 'COMPLETED', 'FAILED'
            )
        )
);

CREATE TABLE staging.dblp_raw (
    batch_id UUID NOT NULL
        REFERENCES staging.dblp_import_batch,
    row_no BIGINT NOT NULL CHECK (row_no > 0),
    raw_record JSONB NOT NULL,
    PRIMARY KEY (batch_id, row_no)
);

CREATE TABLE staging.dblp_import_error (
    batch_id UUID NOT NULL,
    row_no BIGINT NOT NULL,
    reason TEXT NOT NULL
        CHECK (btrim(reason) <> ''),
    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, row_no),
    FOREIGN KEY (batch_id, row_no)
        REFERENCES staging.dblp_raw (
            batch_id, row_no
        )
);

CREATE TABLE staging.dblp_person_map (
    dblp_pid TEXT PRIMARY KEY
        CHECK (btrim(dblp_pid) <> ''),
    person_id BIGINT NOT NULL UNIQUE
        REFERENCES core.person
);

CREATE TABLE staging.dblp_publication_map (
    dblp_key TEXT PRIMARY KEY
        CHECK (btrim(dblp_key) <> ''),
    publication_id BIGINT NOT NULL UNIQUE
        REFERENCES core.publication
);

-- The importer can operate on staging data only.
-- Core writes will use a dedicated import function.

GRANT SELECT, INSERT, UPDATE
ON staging.dblp_import_batch
TO app_import;

GRANT SELECT, INSERT
ON staging.dblp_raw,
   staging.dblp_import_error
TO app_import;

GRANT SELECT
ON staging.dblp_person_map,
   staging.dblp_publication_map
TO app_import;
