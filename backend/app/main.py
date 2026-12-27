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
from app.core.db import SessionLocal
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
