"""Removes old demo users and their data. Runs only when DEMO_MODE is on: once at startup, then
every DEMO_CLEANUP_INTERVAL_MINUTES, as a background task started in the app lifespan.

A demo user expires DEMO_USER_TTL_HOURS after their demo_sessions row was created (the default,
6 hours, matches the demo token's lifetime). Only users that have a demo_sessions row AND an
@demo.local email are ever selected (see DemoRepository), so a real account cannot be picked up.
"""
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

import database
from demo.guards import demo_mode_enabled
from demo.limits import _int_env, today_key
from repositories.demo_log_repo import DemoLogRepository
from repositories.demo_repo import DemoRepository
from services.agent_service import delete_thread_checkpoints

# uvicorn configures this logger at INFO, so the one-line summary shows up in the server log
logger = logging.getLogger("uvicorn.error")
_repo = DemoRepository()
_log_repo = DemoLogRepository()

_START_LOG_KEEP = timedelta(hours=1)
_DAILY_USAGE_KEEP_DAYS = 7
USAGE_LOG_KEEP_DAYS = 30  # the demo usage log (models.DemoUsageLog) outlives the demo users


def cleanup_interval_minutes() -> int:
    return max(1, _int_env("DEMO_CLEANUP_INTERVAL_MINUTES", 30))


def user_ttl_hours() -> int:
    return max(1, _int_env("DEMO_USER_TTL_HOURS", 6))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # the database stores naive UTC


async def run_cleanup() -> dict[str, int]:
    """One pass. Returns what was deleted. Does nothing when DEMO_MODE is off."""
    totals = {"users": 0, "transactions": 0, "threads": 0, "starts": 0, "daily_rows": 0, "log_rows": 0, "failed": 0}
    if not demo_mode_enabled():
        return totals

    now = _utc_now()
    async with database.async_session_maker() as session:
        expired = await _repo.expired_demo_user_ids(session, now - timedelta(hours=user_ttl_hours()))

    for user_id in expired:
        try:
            async with database.async_session_maker() as session:
                thread_ids = await _repo.thread_ids_for_user(session, user_id)
                # Checkpoints first: if this fails the user's rows stay and the next run retries
                await delete_thread_checkpoints(thread_ids)
                counts = await _repo.delete_demo_user(session, user_id)
            totals["users"] += counts["users"]
            totals["transactions"] += counts["transactions"]
            totals["threads"] += counts["threads"]
        except Exception:
            totals["failed"] += 1
            logger.exception("Demo cleanup could not remove user %s; will retry next run", user_id)

    async with database.async_session_maker() as session:
        totals["starts"] = await _repo.delete_starts_before(session, now - _START_LOG_KEEP)
        cutoff_day = date.fromisoformat(today_key()) - timedelta(days=_DAILY_USAGE_KEEP_DAYS)
        totals["daily_rows"] = await _repo.delete_daily_usage_before(session, cutoff_day.isoformat())
        totals["log_rows"] = await _log_repo.delete_before(session, now - timedelta(days=USAGE_LOG_KEEP_DAYS))
    return totals


async def _run_and_log() -> None:
    try:
        t = await run_cleanup()
        logger.info(
            "Demo cleanup: removed %d users (%d transactions, %d threads), %d start rows, "
            "%d daily-usage rows, %d old usage-log rows; %d users failed",
            t["users"], t["transactions"], t["threads"], t["starts"], t["daily_rows"], t["log_rows"], t["failed"],
        )
    except Exception:
        logger.exception("Demo cleanup run failed; the app keeps running")


async def cleanup_loop() -> None:
    """Run once now, then every DEMO_CLEANUP_INTERVAL_MINUTES until cancelled."""
    while True:
        await _run_and_log()
        await asyncio.sleep(cleanup_interval_minutes() * 60)


def start_cleanup_task() -> "asyncio.Task | None":
    """Start the background task (None when DEMO_MODE is off)."""
    if not demo_mode_enabled():
        return None
    return asyncio.create_task(cleanup_loop(), name="demo-cleanup")


async def stop_cleanup_task(task: "asyncio.Task | None") -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
