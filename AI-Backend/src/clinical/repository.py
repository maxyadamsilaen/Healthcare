"""The only application SQL boundary. No connection is held during model calls."""

import asyncio
import hmac
from contextlib import asynccontextmanager
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Stored:
    result_id: UUID
    document: str
    gateway: UUID
    attempts: int
    status: str = "already_saved"

    def result(self):
        return ClinicalNoteResult.model_validate_json(self.document)


def unavailable():
    return Failure(503, "result_store_unavailable")


FIELDS = "result_id, result, gateway_request_id, attempt_count, fingerprint"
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
            port=55434,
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

    async def _insert(self, s, result_id):
        owner = s.owner
        async with self.connection() as db, db.transaction():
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
                if (
                    not stored
                    or stored.result()
                    != ClinicalNoteResult.model_validate_json(s.document)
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
