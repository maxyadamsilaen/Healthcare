"""The only application SQL boundary. No connection is held during model calls."""

import asyncio
import hmac
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]

from .models import ClinicalNoteResult
from .protocol import Failure


@dataclass(frozen=True)
class Identity:
    principal: str
    operation: UUID
    fingerprint: bytes

    @classmethod
    def bind(cls, cfg, note, key):
        secret = cfg.results_fingerprint_key.get_secret_value().encode()
        if len(secret) < 32:
            raise unavailable()

        def mac(domain, value):
            return hmac.digest(secret, domain + value.encode(), "sha256")

        return cls(
            mac(b"principal:", cfg.ai_backend_api_key.get_secret_value()).hex(),
            key,
            mac(b"note:", note.model_dump_json()),
        )


@dataclass(frozen=True)
class Snapshot:
    owner: Identity
    language: str
    document: str
    attempts: int
    trace: UUID
    gateway: UUID
    model: str
    validated: datetime
    execution: UUID
    mode: str
    schema: str = "de-v1"


@dataclass(frozen=True)
class Stored:
    result_id: UUID
    document: str
    gateway: UUID
    attempts: int
    provider: str
    model: str
    simulated: bool
    status: str = "already_saved"
    transaction_seconds: float | None = None

    def result(self):
        return ClinicalNoteResult.model_validate_json(self.document)


def unavailable():
    return Failure(503, "result_store_unavailable")


FIELDS = "result_id, result, gateway_request_id, attempt_count, fingerprint,provider,model,simulated"
READ = f"SELECT {FIELDS} FROM clinical.extraction_results WHERE principal_id=$1 AND operation_id=$2"
WRITE = f"""INSERT INTO clinical.extraction_results
(result_id,principal_id,operation_id,fingerprint,language,result,attempt_count,trace_id,gateway_request_id,alias,model,mode,simulated,prompt_version,schema_version,validated_at)
VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7,$8,$9,'chat-fast',$10,$11,$12,'clinical-v1','de-v1',$13)
ON CONFLICT (principal_id,operation_id) DO NOTHING RETURNING {FIELDS}"""


def checked(row, owner, status="already_saved"):
    if row is None:
        return None
    if not hmac.compare_digest(row["fingerprint"], owner.fingerprint):
        raise Failure(409, "idempotency_conflict")
    stored = Stored(
        row["result_id"],
        row["result"],
        row["gateway_request_id"],
        row["attempt_count"],
        row["provider"],
        row["model"],
        row["simulated"],
        status,
    )
    stored.result()
    return stored


TRANSIENT = (
    TimeoutError,
    OSError,
    asyncpg.PostgresConnectionError,
    asyncpg.SerializationError,
    asyncpg.DeadlockDetectedError,
)


class Repository:
    def __init__(self, cfg):
        self.cfg = cfg
        suffix = "_test" if cfg.simulated else ""
        self.name = "healthcare_results" + suffix
        self.user = "results_runtime" + suffix

    async def __aenter__(self):
        self.pool = await asyncpg.create_pool(
            host="127.0.0.1",
            port=self.cfg.results_port,
            database=self.name,
            user=self.user,
            password=self.cfg.results_password.get_secret_value(),
            ssl=False,
            min_size=0,
            max_size=3,
            timeout=1.5,
            command_timeout=1.5,
        )
        return self

    async def __aexit__(self, *args):
        await self.pool.close()

    @asynccontextmanager
    async def connection(self):
        if (
            not self.cfg.local
            or len(self.cfg.results_fingerprint_key.get_secret_value()) < 32
            or not self.cfg.results_password.get_secret_value()
        ):
            raise unavailable()
        async with self.pool.acquire(timeout=1.5) as db:
            identity = await db.fetchrow("""SELECT current_database(), current_user,
            has_schema_privilege('clinical','USAGE') AND
            NOT has_schema_privilege('clinical','CREATE') AND
            NOT has_any_column_privilege('clinical.extraction_results','UPDATE') AND
            NOT (SELECT bool_or(has_column_privilege('clinical.extraction_operations',c,'UPDATE'))
              FROM unnest(ARRAY['principal_id','operation_id','fingerprint','mode','attempt_limit','created_at','provider','model','simulated']) c) AND
            has_table_privilege('clinical.extraction_operations','SELECT') AND
            has_table_privilege('clinical.extraction_operations','INSERT') AND
            NOT has_table_privilege('clinical.extraction_operations','DELETE,TRUNCATE,UPDATE') AND
            (SELECT bool_and(has_column_privilege('clinical.extraction_operations',c,'UPDATE'))
              FROM unnest(ARRAY['used','state','execution','lease_until','error_code','error_status','updated_at']) c) AND
            has_table_privilege('clinical.extraction_results','SELECT') AND
            has_table_privilege('clinical.extraction_results','INSERT') AND NOT
            has_table_privilege('clinical.extraction_results','UPDATE,DELETE,TRUNCATE')""")
            if db.get_server_version().major != 17 or tuple(identity) != (
                self.name,
                self.user,
                True,
            ):
                raise unavailable()
            yield db

    async def find(self, owner=None):
        try:
            async with self.connection() as db:
                if owner is not None:
                    return checked(
                        await db.fetchrow(READ, owner.principal, owner.operation), owner
                    )
        except Failure:
            raise
        except Exception:
            raise unavailable() from None

    @asynccontextmanager
    async def transaction(self):
        try:
            async with self.connection() as db, db.transaction():
                yield db
        except Failure:
            raise
        except Exception:
            raise unavailable() from None

    async def claim(self, owner, ids, *, waiting=False):
        keys = (owner.principal, owner.operation)
        async with self.transaction() as db:
            await db.execute(
                """INSERT INTO clinical.extraction_operations
              (principal_id,operation_id,fingerprint,mode,attempt_limit,state,execution,lease_until,model,simulated)
              VALUES ($1,$2,$3,$4,$5,'ACTIVE',$6,clock_timestamp()+interval '60 seconds',$7,$8)
              ON CONFLICT DO NOTHING""",
                *keys,
                owner.fingerprint,
                self.cfg.llm_expected_gateway_mode,
                self.cfg.extraction_max_attempts,
                ids.execution,
                self.cfg.vendor_model,
                self.cfg.simulated,
            )
            row = await db.fetchrow(
                """SELECT *, lease_until>clock_timestamp() AS held
              FROM clinical.extraction_operations WHERE principal_id=$1 AND operation_id=$2 FOR UPDATE""",
                *keys,
            )
            if not hmac.compare_digest(row["fingerprint"], owner.fingerprint):
                raise Failure(409, "idempotency_conflict")
            ids.used, ids.limit, ids.state = (
                row["used"],
                row["attempt_limit"],
                row["state"],
            )
            if ids.state == "SAVED":
                stored = checked(await db.fetchrow(READ, *keys), owner)
                if not stored:
                    raise unavailable()
                return stored
            if ids.state in ("EXHAUSTED", "SPENT", "FATAL"):
                raise Failure(row["error_status"], row["error_code"])
            if (
                row["provider"] != self.cfg.llm_expected_gateway_mode
                or row["model"] != self.cfg.vendor_model
                or row["simulated"] is not self.cfg.simulated
            ):
                raise Failure(409, "operation_origin_conflict")
            if waiting and ids.state == "INTERRUPTED":
                raise Failure(
                    row["error_status"],
                    row["error_code"],
                    "2" if row["error_status"] == 429 else None,
                )
            if row["execution"] == ids.execution:
                return None
            if row["held"]:
                raise Failure(429, "operation_busy", "2")
            if ids.used == ids.limit:
                await db.execute(
                    """UPDATE clinical.extraction_operations SET state='SPENT',error_status=503,
                error_code='quota_uncertain',execution=NULL,lease_until=NULL,updated_at=clock_timestamp()
                WHERE principal_id=$1 AND operation_id=$2""",
                    *keys,
                )
                ids.state = "SPENT"
            else:
                await db.execute(
                    """UPDATE clinical.extraction_operations SET state='ACTIVE',execution=$3,
                    lease_until=clock_timestamp()+interval '60 seconds',updated_at=clock_timestamp(),error_status=NULL,error_code=NULL
                    WHERE principal_id=$1 AND operation_id=$2""",
                    *keys,
                    ids.execution,
                )
                ids.state = "ACTIVE"
                return None
        raise Failure(503, "quota_uncertain")

    async def reserve(self, owner, ids):
        async with self.transaction() as db:
            used = await db.fetchval(
                """UPDATE clinical.extraction_operations SET used=used+1,updated_at=clock_timestamp()
                WHERE principal_id=$1 AND operation_id=$2 AND execution=$3 AND fingerprint=$4 AND used=$5
                AND state='ACTIVE' AND used<attempt_limit AND lease_until>clock_timestamp() RETURNING used""",
                owner.principal,
                owner.operation,
                ids.execution,
                owner.fingerprint,
                ids.used,
            )
            if used is None:
                raise Failure(409, "execution_expired")
        ids.used = used

    async def interrupt(self, owner, ids, exc):
        if ids.used == ids.limit:
            state = "EXHAUSTED" if exc.code == "invalid_model_output" else "SPENT"
        elif exc.status in (422, 502) and not exc.transient:
            state = "FATAL"
        else:
            state = "INTERRUPTED"
        async with self.transaction() as db:
            updated = await db.fetchval(
                """UPDATE clinical.extraction_operations SET state=$4,error_status=$5,error_code=$6,
             execution=NULL,lease_until=NULL,updated_at=clock_timestamp()
             WHERE principal_id=$1 AND operation_id=$2 AND execution=$3 AND state='ACTIVE'
             AND lease_until>clock_timestamp() RETURNING state""",
                owner.principal,
                owner.operation,
                ids.execution,
                state,
                exc.status,
                exc.code,
            )
            if updated:
                ids.state = updated

    async def _insert(self, s, result_id):
        async with self.connection() as db:
            start = time.monotonic()
            async with db.transaction():
                stored = await self._write(db, s, result_id)
            return replace(stored, transaction_seconds=time.monotonic() - start)

    async def _write(self, db, s, result_id):
        owner = s.owner
        finalized = await db.fetchval(
            """UPDATE clinical.extraction_operations SET state='SAVED',
            execution=NULL,lease_until=NULL,updated_at=clock_timestamp()
            WHERE principal_id=$1 AND operation_id=$2 AND execution=$3 AND fingerprint=$4
            AND used=$5 AND mode=$6 AND model=$7 AND state='ACTIVE' AND lease_until>clock_timestamp() RETURNING used""",
            owner.principal,
            owner.operation,
            s.execution,
            owner.fingerprint,
            s.attempts,
            s.mode,
            s.model,
        )
        if not finalized:
            existing = checked(
                await db.fetchrow(READ, owner.principal, owner.operation), owner
            )
            if existing and existing.result() == ClinicalNoteResult.model_validate_json(
                s.document
            ):
                return existing
            raise Failure(409, "execution_expired")
        row = await db.fetchrow(
            WRITE,
            result_id,
            owner.principal,
            owner.operation,
            owner.fingerprint,
            s.language,
            s.document,
            s.attempts,
            s.trace,
            s.gateway,
            s.model,
            self.cfg.llm_expected_gateway_mode,
            self.cfg.simulated,
            s.validated,
        )
        if row is None:
            stored = checked(
                await db.fetchrow(READ, owner.principal, owner.operation), owner
            )
            if not stored or stored.result() != ClinicalNoteResult.model_validate_json(
                s.document
            ):
                raise Failure(409, "idempotency_conflict")
        else:
            stored = checked(row, owner, "saved")
        return stored

    async def save(self, snapshot, end, clock):
        result_id = uuid4()
        try:
            for attempt in range(2):
                try:
                    async with asyncio.timeout(end - clock() - 0.2):
                        return await self._insert(snapshot, result_id)
                except TRANSIENT:
                    if end - clock() <= 0.3:
                        raise unavailable() from None
                    stored = await self.find(snapshot.owner)
                    if stored:
                        if stored.result() != ClinicalNoteResult.model_validate_json(
                            snapshot.document
                        ):
                            raise Failure(409, "idempotency_conflict") from None
                        return stored
                    if attempt or end - clock() < 1:
                        raise unavailable() from None
        except Failure:
            raise
        except Exception:
            raise unavailable() from None
