-- The owner runs the entire upgrade in one transaction. Only replace the two
-- database-specific checks from 001 and 002. Keep the existing unique keys.
DO $$
DECLARE old_check record;
BEGIN
  IF current_database() NOT IN ('healthcare_results','healthcare_results_test') THEN
    RAISE EXCEPTION 'wrong results database';
  END IF;
  FOR old_check IN SELECT conrelid::regclass AS rel, conname FROM pg_constraint
    WHERE conrelid IN ('clinical.extraction_operations'::regclass,'clinical.extraction_results'::regclass)
      AND contype='c' AND pg_get_constraintdef(oid) LIKE '%current_database()%'
  LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I',old_check.rel,old_check.conname);
  END LOOP;
END $$;

ALTER TABLE clinical.extraction_results
  ADD COLUMN provider text GENERATED ALWAYS AS (mode) STORED,
  ADD CONSTRAINT result_origin CHECK (
    simulated=(current_database()='healthcare_results_test') AND (
      (mode='gemini' AND model='gemini-3.5-flash-lite') OR
      (mode='openai' AND model='gpt-6-luna') OR
      (mode='offline' AND simulated AND model='synthetic-small') OR
      (mode='ollama' AND NOT simulated AND model='gemma3:4b')
    )
  );
ALTER TABLE clinical.extraction_operations
  ADD COLUMN provider text GENERATED ALWAYS AS (mode) STORED,
  ADD COLUMN model text,
  ADD COLUMN simulated boolean NOT NULL DEFAULT (current_database()='healthcare_results_test');
UPDATE clinical.extraction_operations o SET model=r.model
  FROM clinical.extraction_results r
  WHERE (r.principal_id,r.operation_id)=(o.principal_id,o.operation_id);
ALTER TABLE clinical.extraction_operations ADD CONSTRAINT operation_origin CHECK (
  simulated=(current_database()='healthcare_results_test') AND (
    (mode='gemini' AND model IS NOT NULL AND model='gemini-3.5-flash-lite') OR
    (mode='openai' AND model IS NOT NULL AND model='gpt-6-luna') OR
    (mode='offline' AND simulated AND (model IS NULL OR model='synthetic-small')) OR
    (mode='ollama' AND NOT simulated AND (model IS NULL OR model='gemma3:4b'))
  )
);
-- Historical rows remain readable. No new inserts may use a retired origin.
CREATE FUNCTION clinical.require_active_origin() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.mode NOT IN ('gemini','openai') THEN
    RAISE EXCEPTION 'retired origin' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER active_operation BEFORE INSERT ON clinical.extraction_operations
  FOR EACH ROW EXECUTE FUNCTION clinical.require_active_origin();
CREATE TRIGGER active_result BEFORE INSERT ON clinical.extraction_results
  FOR EACH ROW EXECUTE FUNCTION clinical.require_active_origin();
