CREATE TABLE clinical.extraction_operations (
    principal_id text NOT NULL,
    operation_id uuid NOT NULL,
    mode text NOT NULL CHECK (
        (current_database()='healthcare_results_test' AND mode='offline') OR
        (current_database()='healthcare_results' AND mode='ollama')),
    fingerprint bytea NOT NULL CHECK(octet_length(fingerprint)=32),
    attempt_limit smallint NOT NULL CHECK(attempt_limit BETWEEN 1 AND 10),
    used smallint NOT NULL DEFAULT 0 CHECK(used BETWEEN 0 AND attempt_limit),
    state text NOT NULL CHECK(state IN ('ACTIVE','INTERRUPTED','EXHAUSTED','SPENT','FATAL','SAVED')),
    execution uuid,
    lease_until timestamptz,
    error_code text CHECK(error_code ~ '^[a-z_]{1,64}$'),
    error_status smallint CHECK(error_status BETWEEN 400 AND 599),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(principal_id,operation_id),
    CHECK ((state='ACTIVE')=(execution IS NOT NULL)),
    CHECK ((state='ACTIVE')=(lease_until IS NOT NULL)),
    CHECK (state NOT IN ('EXHAUSTED','SPENT') OR used=attempt_limit),
    CHECK (state!='SAVED' OR used>0)
);
INSERT INTO clinical.extraction_operations
(principal_id,operation_id,mode,fingerprint,attempt_limit,used,state,created_at,updated_at)
SELECT principal_id,operation_id,mode,fingerprint,10,attempt_count,'SAVED',validated_at,saved_at
FROM clinical.extraction_results;
