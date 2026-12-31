-- $1 = principal, $2 = trace. Jalankan masing-masing dengan bind parameter.
WITH scoped AS (
 SELECT * FROM llm_gateway.llm_usage_logs WHERE principal=$1 AND trace=$2
), attempts AS (
 SELECT a.request_id,count(*) FILTER(WHERE kind IN ('fallback','failover')) switches,
 sum(a.duration) provider_ms,count(*) FILTER(WHERE a.error IS NOT NULL) errors
 FROM llm_gateway.provider_attempts a JOIN scoped USING(request_id) GROUP BY a.request_id
)
SELECT count(*) requests,sum(errors) attempt_errors,sum(switches) switches,
 sum(inputs) inputs,sum(outputs) outputs,sum(usd) FILTER(WHERE simulated) simulated_usd,
 sum(usd) FILTER(WHERE NOT simulated) estimated_usd,
 count(*) FILTER(WHERE inputs IS NULL OR outputs IS NULL) incomplete,
 percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY duration) gateway_ms,
 avg(provider_ms) avg_provider_ms,avg(ttft) ttft_ms,
 max(started+duration*interval '1 millisecond')-min(started) span
FROM scoped LEFT JOIN attempts USING(request_id);
SELECT l.started,l.request_id,l.status,l.error,a.* FROM llm_gateway.llm_usage_logs l
LEFT JOIN llm_gateway.provider_attempts a USING(request_id)
WHERE l.principal=$1 AND l.trace=$2 ORDER BY l.started,a.ordinal;
