"""Warm-up at server start, so the first question of the first visitor is not the slow one.

The first call to each Gemini endpoint pays for lazy imports, a new client and a new connection
(DNS, TLS). This does those once, in the background, with tiny requests. Nothing here is traced in
Langfuse or counted against any visitor's question or token limits. A failure only logs a warning.
"""
import asyncio
import logging
import os

from services.scope_guard import scope_guard_mode, warm_up_guard

logger = logging.getLogger(__name__)

WARM_UP_TIMEOUT_S = 20


def warm_up_enabled() -> bool:
    """WARM_UP=false turns it off (the tests do). On by default."""
    return os.getenv("WARM_UP", "true").strip().lower() not in ("false", "0", "off", "no")


async def _warm_agent_model() -> None:
    from services.agent_service import _model  # the agent's client is created when it is imported

    async with asyncio.timeout(WARM_UP_TIMEOUT_S):
        await _model._provider.warm_up()


async def warm_up() -> None:
    """Never raises: each step logs its own failure as a warning."""
    steps = {"scope guard": warm_up_guard(), "agent model": _warm_agent_model()}
    results = await asyncio.gather(*steps.values(), return_exceptions=True)
    for name, result in zip(steps, results):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            logger.warning("Warm-up of the %s failed (the first question may be slower): %r", name, result)
    logger.info("Warm-up finished (scope guard mode: %s)", scope_guard_mode())


def start_warm_up() -> asyncio.Task | None:
    """Start the warm-up in the background; None if it is switched off."""
    return asyncio.create_task(warm_up(), name="warm-up") if warm_up_enabled() else None


async def stop_warm_up(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except BaseException:  # cancelled, or already failed: both are fine at shutdown
        pass
