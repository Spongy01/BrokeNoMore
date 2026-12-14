from dotenv import load_dotenv
load_dotenv()

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from database import init_db
from errors import ErrorShieldMiddleware, http_exception_handler
from demo.cleanup import start_cleanup_task, stop_cleanup_task
from demo.guards import check_jwt_secret, demo_mode_enabled
from models import DemoDailyUsage, DemoSession, DemoStart, DemoUsage, DemoUsageLog, PasswordResetToken, Transaction, User, UserThread  # noqa: F401 — register all tables
from routers import admin, transactions, query
from routers.auth import router as auth_router
from services.agent_service import close_graph
from services.warmup import start_warm_up, stop_warm_up


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_jwt_secret()
    await init_db()
    cleanup_task = start_cleanup_task()  # None unless DEMO_MODE is on
    warm_up_task = start_warm_up()  # background: startup is not held up by it
    yield
    await stop_warm_up(warm_up_task)
    await stop_cleanup_task(cleanup_task)
    await close_graph()  # close the checkpointer connection so the process can exit


app = FastAPI(title="BrokeNoMore API", version="2.0.0", lifespan=lifespan)


def allowed_origins() -> list[str]:
    """Browser origins allowed to call the API: ALLOWED_ORIGINS, comma-separated. Defaults to the
    local frontend. A trailing slash is dropped, since browsers send origins without one."""
    raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000")
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()] or ["http://localhost:3000"]


# Every error is JSON with a code. The shield is added first, so it sits inside CORS (the last
# middleware added is the outermost): even a crash gets CORS headers. See errors.py.
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_middleware(ErrorShieldMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(transactions.router)
app.include_router(query.router)
app.include_router(admin.router)  # answers 404 unless ADMIN_TOKEN is set

# DEMO_MODE is for the hosted demo only; with it off, /demo/start does not exist
if demo_mode_enabled():
    from demo.router import router as demo_router

    app.include_router(demo_router)


@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    """For the host's health check: touches neither the database nor Gemini."""
    return {"status": "ok"}


@app.get("/")
async def health_check():
    return {"status": "ok", "version": "2.0.0"}
