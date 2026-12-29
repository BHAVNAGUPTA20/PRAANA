"""PRAANA API – PREPARE → RECOVER → RECONNECT.

Working specification build. Not approved for clinical use (see docs/LIMITATIONS.md)."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, episodes, governance, people
from app.core.config import get_settings
from app.core.db import SessionLocal, engine
from app.services.alerts import run_escalations

log = logging.getLogger("praana")


async def _escalation_loop():
    s = get_settings()
    while True:
        await asyncio.sleep(s.escalation_loop_seconds)
        try:
            db = SessionLocal()
            n = run_escalations(db)
            if n:
                log.info("escalated %d alerts", len(n))
            db.close()
        except Exception as e:  # never let the loop die silently
            log.exception("escalation loop error: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_escalation_loop()) if get_settings().env != "test" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="PRAANA API", version="0.1.0",
              description="PRAANA perioperative cancer-care platform. Identifiers follow Blueprint v4.0 (CLN, RUL, SCR, ALT, PTH, EDU, DPDP, TST). "
                          "Rules ship as DRAFT; LOCAL-PROTOCOL-REQUIRED values must be approved before activation. Synthetic data only in development.",
              lifespan=lifespan)
s = get_settings()


# Registered BEFORE CORSMiddleware so it sits inside it: an unexpected error becomes a JSON 500 that still
# carries CORS headers. Without this, browsers report every server error as "Failed to fetch" / CORS.
@app.middleware("http")
async def catch_unhandled(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal error – the event has been logged"})


app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",")], allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal error – the event has been logged"})


for r in (auth.router, people.router, episodes.router, governance.router):
    app.include_router(r, prefix="/api/v1")


@app.get("/api/v1/health", tags=["System"])
def health():
    return {"status": "ok", "env": s.env, "build": "working-specification – not for clinical use"}


def _db_error_kind(e: Exception) -> str:
    """Classify a database failure without revealing hosts, users or passwords."""
    msg = str(e).lower()
    for needle, kind in (("password authentication failed", "authentication_failed: check PRAANA_DATABASE_URL user/password"),
                         ("could not translate host", "host_not_found: check the Neon host name"),
                         ("name or service not known", "host_not_found: check the Neon host name"),
                         ('database "', "database_not_found: check the database name at the end of the URL (Neon default: neondb)"),
                         ("does not exist", "schema_missing: run 'alembic upgrade head' against this database"),
                         ("ssl", "ssl_error: keep ?sslmode=require in the URL"),
                         ("timeout", "timeout: database unreachable or still waking up"),
                         ("connection refused", "unreachable: check the Neon host and that the project is active"),
                         ("can't load plugin", "bad_url_scheme: URL must start with postgresql://")):
        if needle in msg:
            return kind
    return type(e).__name__


@app.get("/api/v1/health/db", tags=["System"])
def health_db():
    from sqlalchemy import text
    try:
        with engine().connect() as c:
            c.execute(text("select 1"))
            rev = c.execute(text("select version_num from alembic_version")).scalar()
            rules = c.execute(text("select count(*) from rule_versions")).scalar()
            notices = c.execute(text("select count(*) from notices")).scalar()
            lessons = c.execute(text("select count(*) from education_items")).scalar()
            demo = c.execute(text("select count(*) from users where is_synthetic")).scalar()
        return {"database": "ok", "schema_revision": rev, "rules_seeded": rules, "notices": notices, "education_items": lessons,
                # Patients cannot get past the consent screen without these rows: python -m app.seed reference
                "reference_data": "ok" if rules and notices and lessons else "missing",
                "synthetic_users": demo,
                "demo_mode": s.demo_mode, "cors_origins": [o.strip() for o in s.cors_origins.split(",")]}
    except Exception as e:  # report the class of failure only
        log.exception("database health check failed")
        return JSONResponse(status_code=503, content={"database": "error", "kind": _db_error_kind(e)})
