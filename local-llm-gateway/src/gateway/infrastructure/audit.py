import asyncio
import json
import logging

from gateway.domain.contracts import Fault

LOG = "llm_gateway.llm_usage_logs"
DETAIL = "llm_gateway.provider_attempts"
COLUMNS = [
    "request_id",
    "principal",
    "trace",
    "client_request_id",
    "app",
    "feature",
    "alias",
    "model",
    "deployment",
    "version",
    "mode",
    "provider",
    "simulated",
    "started",
    "duration",
    "ttft",
    "status",
    "error",
    "skips",
    "inputs",
    "outputs",
    "cached",
    "usd",
]
FIELDS = [
    "request_id",
    "ordinal",
    "deployment",
    "model",
    "kind",
    "reason",
    "status",
    "error",
    "duration",
]


def insert(table, fields):
    return f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('$' + str(i + 1) for i in range(len(fields)))})"


FILTER = """ WHERE principal=$1 AND ($2::text IS NULL OR trace=$2)
AND ($3::text IS NULL OR alias=$3) AND ($4::text IS NULL OR status=$4)
AND ($5::timestamptz IS NULL OR started >= $5) AND ($6::timestamptz IS NULL OR started < $6)"""


class Repository:
    def __init__(self, pool):
        self.pool = pool

    async def save(self, row):
        values = row | {"skips": json.dumps(row["skips"])}
        async with self.pool.acquire() as db, db.transaction():
            await db.execute(insert(LOG, COLUMNS), *[values.get(k) for k in COLUMNS])
            await db.executemany(
                insert(DETAIL, FIELDS),
                [
                    [row["request_id"], *[a.get(k) for k in FIELDS[1:]]]
                    for a in row["attempts"]
                ],
            )

    async def usage(self, client, trace, alias, status, start, end, limit, offset):
        if not client.audit:
            raise Fault(403, "forbidden")
        args = (client.id, trace, alias, status, start, end)
        async with (
            self.pool.acquire() as db,
            db.transaction(isolation="repeatable_read", readonly=True),
        ):
            totals = await db.fetchrow(
                f"""SELECT count(*) AS requests,sum(inputs) inputs,sum(outputs) outputs,sum(cached) cached,avg(duration) latency,
   sum(usd) FILTER (WHERE simulated) simulated_usd,sum(usd) FILTER (WHERE NOT simulated) estimated_usd,
   count(*) FILTER (WHERE inputs IS NULL OR outputs IS NULL) incomplete FROM {LOG}"""
                + FILTER,
                *args,
            )
            rows = await db.fetch(
                f"SELECT * FROM {LOG}"
                + FILTER
                + " ORDER BY started DESC,request_id LIMIT $7 OFFSET $8",
                *args,
                limit,
                offset,
            )
            return dict(totals=dict(totals), data=[dict(r) for r in rows])

    async def detail(self, client, rid):
        if not client.audit:
            raise Fault(403, "forbidden")
        rows = await self.pool.fetch(
            f"""SELECT l.*,to_jsonb(a) attempt FROM {LOG} l LEFT JOIN {DETAIL} a USING(request_id)
  WHERE l.principal=$1 AND l.request_id=$2 ORDER BY a.ordinal""",
            client.id,
            rid,
        )
        if not rows:
            raise Fault(404, "not_found")
        result = dict(rows[0])
        result.pop("attempt")
        attempts = [json.loads(r["attempt"]) for r in rows if r["attempt"]]
        return result | dict(
            attempts=attempts,
            attempt_count=len(attempts),
            retry=sum(a["kind"] == "retry" for a in attempts),
            fallback=any(a["kind"] in ("fallback", "failover") for a in attempts),
        )


class Audit:
    def __init__(self, repo, size=256, workers=7, timeout=10):
        self.repo, self.timeout = repo, timeout
        self.queue: asyncio.Queue = asyncio.Queue(size)
        self.lost = 0
        self.inflight = 0
        self.tasks = [asyncio.create_task(self.worker()) for _ in range(workers)]

    def drop(self):
        self.lost += 1
        logging.warning(json.dumps(dict(event="audit_lost", lost=self.lost)))

    def submit(self, row):
        logging.info(
            json.dumps(
                {
                    k: row.get(k)
                    for k in (
                        "request_id",
                        "mode",
                        "status",
                        "deployment",
                        "duration",
                        "skips",
                    )
                }
            )
        )
        try:
            self.queue.put_nowait(row)
        except asyncio.QueueFull:
            self.drop()

    async def worker(self):
        while True:
            row = await self.queue.get()
            self.inflight += 1
            try:
                await asyncio.wait_for(self.repo.save(row), self.timeout)
            except Exception:
                self.drop()
            finally:
                self.inflight -= 1
                self.queue.task_done()

    async def flush(self):
        await self.queue.join()

    async def close(self, timeout=5):
        try:
            await asyncio.wait_for(self.flush(), timeout)
        except TimeoutError:
            self.lost += self.queue.qsize() + self.inflight
            logging.warning(
                json.dumps(dict(event="audit_drain_timeout", lost=self.lost))
            )
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
