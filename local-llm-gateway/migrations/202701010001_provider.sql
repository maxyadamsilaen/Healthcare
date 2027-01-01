-- migrate:up
ALTER TABLE llm_gateway.llm_usage_logs ADD COLUMN provider text CHECK (provider IN ('gemini','openai'));
-- migrate:down
ALTER TABLE llm_gateway.llm_usage_logs DROP COLUMN provider;
