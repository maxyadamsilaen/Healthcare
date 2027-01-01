"""Local provisioning. Only fixed database and role identifiers reach DDL."""

import asyncio
import os
import secrets
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import asyncpg
from dotenv import dotenv_values

port = int(os.getenv("RESULTS_PORT", "55434"))
file = Path(".results.env" if port == 55434 else f".run/results-{port}.env")


def secrets_file():
    return dotenv_values(file, interpolate=False)


def profile(mode):
    if mode not in ("test", "gemini", "openai"):
        raise ValueError()
    return "_test" if mode == "test" else ""


def runtime(mode):
    values = secrets_file()
    return dict(
        RESULTS_PORT=str(port),
        RESULTS_PASSWORD=values["RUNTIME" + profile(mode).upper()],
        RESULTS_FINGERPRINT_KEY=values["FINGERPRINT_KEY"],
    )


def bootstrap():
    file.parent.mkdir(exist_ok=True, mode=0o700)
    if not file.exists():
        with open(file, "x", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            for name in (
                "RESULTS_ADMIN_PASSWORD",
                "OWNER",
                "OWNER_TEST",
                "RUNTIME",
                "RUNTIME_TEST",
                "FINGERPRINT_KEY",
            ):
                out.write(name + "=" + secrets.token_hex(32) + "\n")
    subprocess.run(
        [
            "docker",
            "compose",
            "--project-name",
            "healthcare-results" if port == 55434 else f"hc-results-{port}",
            "--env-file",
            str(file),
            "up",
            "--wait",
            "-d",
            "--no-recreate",
            "results",
        ],
        env={
            "RESULTS_PORT": str(port),
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
        },
        check=True,
    )


async def connect(database, user, password):
    db = await asyncpg.connect(
        host="127.0.0.1",
        port=port,
        user=user,
        database=database,
        password=password,
        ssl=False,
        timeout=4,
        command_timeout=6,
    )
    if db.get_server_version().major != 17 or tuple(
        await db.fetchrow("SELECT current_database(), current_user")
    ) != (database, user):
        await db.close()
        raise ValueError()
    return db


async def migrate(mode):
    v = secrets_file()
    suffix = profile(mode)
    name, owner, role = [
        base + suffix
        for base in ("healthcare_results", "results_owner", "results_runtime")
    ]
    db = await connect("postgres", "results_admin", v["RESULTS_ADMIN_PASSWORD"])
    try:
        for user, prefix in ((owner, "OWNER"), (role, "RUNTIME")):
            if not await db.fetchval(
                "SELECT EXISTS(SELECT FROM pg_roles WHERE rolname=$1)", user
            ):
                # CREATE ROLE has no bind slots. Quote the generated credential on the server.
                ddl = await db.fetchval(
                    "SELECT format('CREATE ROLE %I LOGIN PASSWORD %L',$1::text,$2::text)",
                    user,
                    v[prefix + suffix.upper()],
                )
                await db.execute(ddl)
        existing = await db.fetchval(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=$1", name
        )
        if existing is None:
            await db.execute(f"CREATE DATABASE {name} OWNER {owner}")
        elif existing != owner:
            raise ValueError()
    finally:
        await db.close()
    db = await connect(name, owner, v["OWNER" + suffix.upper()])
    try:
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(55434)")
            await db.execute(
                f"REVOKE ALL ON DATABASE {name} FROM PUBLIC; GRANT CONNECT ON DATABASE {name} TO {role}; REVOKE ALL ON SCHEMA public FROM PUBLIC"
            )
            await db.execute(
                "CREATE TABLE IF NOT EXISTS public.schema_migrations(version text PRIMARY KEY)"
            )
            for path in sorted(Path("migrations").glob("*.sql")):
                if not await db.fetchval(
                    "SELECT 1 FROM public.schema_migrations WHERE version=$1", path.name
                ):
                    await db.execute(path.read_text())
                    await db.execute(
                        "INSERT INTO public.schema_migrations VALUES ($1)", path.name
                    )
            await db.execute(
                f"GRANT USAGE ON SCHEMA clinical TO {role}; GRANT SELECT, INSERT ON clinical.extraction_results TO {role}; GRANT SELECT, INSERT, UPDATE(used,state,execution,lease_until,error_code,error_status,updated_at) ON clinical.extraction_operations TO {role}"
            )
    finally:
        await db.close()
    from clinical.config import Settings
    from clinical.repository import Repository

    cfg = Settings(
        _env_file=None,
        llm_expected_gateway_mode="gemini" if mode == "test" else mode,
        llm_require_local_processing=False,
        **{k.lower(): value for k, value in runtime(mode).items()},
    )
    cfg._test_database = mode == "test"
    async with Repository(cfg) as repo:
        await repo.find()
    print(name, "ready")


async def inspect_rows(mode, keys, expected=None, *, caller):
    import hmac

    principal = hmac.digest(
        runtime(mode)["RESULTS_FINGERPRINT_KEY"].encode(),
        b"principal:" + caller.encode(),
        "sha256",
    ).hex()
    suffix = profile(mode)
    db = await connect(
        "healthcare_results" + suffix,
        "results_runtime" + suffix,
        runtime(mode)["RESULTS_PASSWORD"],
    )
    try:
        return await db.fetch(
            "SELECT operation_id, result_id,provider,model, simulated, attempt_count, gateway_request_id, result=$2::jsonb AS matches FROM clinical.extraction_results WHERE operation_id=ANY($1::uuid[]) AND principal_id=$3",
            keys,
            expected,
            principal,
        )
    finally:
        await db.close()


if __name__ == "__main__":
    try:
        if sys.argv[1] == "inspect":
            rows = asyncio.run(
                inspect_rows(
                    sys.argv[2],
                    [UUID(sys.argv[3])],
                    caller=os.getenv("AI_BACKEND_API_KEY")
                    or dotenv_values(".env", interpolate=False)["AI_BACKEND_API_KEY"],
                )
            )
            print("rows", len(rows))
            for row in rows:
                print(
                    "result_id",
                    row["result_id"],
                    "simulated",
                    row["simulated"],
                    "attempt_count",
                    row["attempt_count"],
                )
        else:
            bootstrap()
            for mode in sys.argv[1:]:
                asyncio.run(migrate(mode))
    except Exception:
        raise SystemExit("Results database unavailable or identity mismatch") from None
