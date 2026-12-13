from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import init_db
from demo.cleanup import start_cleanup_task, stop_cleanup_task
from demo.guards import check_jwt_secret, demo_mode_enabled
from models import DemoDailyUsage, DemoSession, DemoStart, DemoUsage, PasswordResetToken, Transaction, User, UserThread  # noqa: F401 — register all tables
from routers import transactions, query
from routers.auth import router as auth_router
from services.agent_service import close_graph


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_jwt_secret()
    await init_db()
    cleanup_task = start_cleanup_task()  # None unless DEMO_MODE is on
    yield
    await stop_cleanup_task(cleanup_task)
    await close_graph()  # close the checkpointer connection so the process can exit


app = FastAPI(title="BrokeNoMore API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(transactions.router)
app.include_router(query.router)

# DEMO_MODE is for the hosted demo only; with it off, /demo/start does not exist
if demo_mode_enabled():
    from demo.router import router as demo_router

    app.include_router(demo_router)


@app.get("/")
async def health_check():
    return {"status": "ok", "version": "2.0.0"}
