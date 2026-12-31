-- migrate:up
CREATE SCHEMA llm_gateway;
CREATE TABLE llm_gateway.llm_usage_logs (
 request_id uuid PRIMARY KEY, principal text NOT NULL, trace text NOT NULL,
 client_request_id text, app text, feature text, alias text NOT NULL,
 model text, deployment text, version text NOT NULL, mode text NOT NULL, simulated boolean NOT NULL,
 started timestamptz NOT NULL, duration double precision NOT NULL, ttft double precision,
 status text NOT NULL CHECK(status IN ('success','partial','failed','cancelled')), error text,
 skips jsonb NOT NULL, inputs bigint, outputs bigint, cached bigint, usd numeric(25,9)
);
CREATE TABLE llm_gateway.provider_attempts(
 request_id uuid REFERENCES llm_gateway.llm_usage_logs NOT NULL,
 ordinal integer NOT NULL, deployment text NOT NULL, model text NOT NULL, kind text NOT NULL,
 reason text, status text NOT NULL, error text, duration double precision NOT NULL,
 PRIMARY KEY(request_id,ordinal)
);
CREATE INDEX by_time ON llm_gateway.llm_usage_logs(principal,started DESC);
CREATE INDEX by_trace ON llm_gateway.llm_usage_logs(principal,trace,started);
CREATE INDEX by_alias ON llm_gateway.llm_usage_logs(principal,alias,started);
CREATE INDEX by_status ON llm_gateway.llm_usage_logs(principal,status,started);
GRANT USAGE ON SCHEMA llm_gateway TO gateway_runtime;
GRANT SELECT,INSERT ON ALL TABLES IN SCHEMA llm_gateway TO gateway_runtime;
-- migrate:down
DROP TABLE llm_gateway.provider_attempts,llm_gateway.llm_usage_logs;
DROP SCHEMA llm_gateway;
