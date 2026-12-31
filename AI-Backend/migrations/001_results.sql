CREATE SCHEMA clinical;
CREATE TABLE clinical.extraction_results (
    result_id uuid PRIMARY KEY,
    operation_id uuid NOT NULL,
    principal_id text NOT NULL,
    fingerprint bytea NOT NULL CHECK (octet_length(fingerprint)=32),
    language text NOT NULL CHECK (language IN ('de','de-DE','de-AT','de-CH')),
    result jsonb NOT NULL CHECK (
        jsonb_typeof(result)='object'
        AND result ?& ARRAY['symptoms','medications','allergies_or_warnings','follow_up_actions','uncertainty_flags']
        AND jsonb_typeof(result->'symptoms')='array'
        AND jsonb_typeof(result->'medications')='array'
        AND jsonb_typeof(result->'allergies_or_warnings')='array'
        AND jsonb_typeof(result->'follow_up_actions')='array'
        AND jsonb_typeof(result->'uncertainty_flags')='array'
    ),
    attempt_count smallint NOT NULL CHECK (attempt_count BETWEEN 1 AND 10),
    trace_id uuid NOT NULL,
    gateway_request_id uuid NOT NULL,
    alias text NOT NULL CHECK (alias='chat-fast'),
    model text NOT NULL,
    mode text NOT NULL,
    simulated boolean NOT NULL,
    prompt_version text NOT NULL,
    schema_version text NOT NULL,
    validated_at timestamptz NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(principal_id, operation_id),
    CHECK ((current_database()='healthcare_results_test' AND mode='offline' AND simulated AND model='synthetic-small')
        OR (current_database()='healthcare_results' AND mode='ollama' AND NOT simulated AND model='gemma3:4b'))
);
