"""Usage limits for the hosted demo. Every function here does nothing unless DEMO_MODE is on,
and only ever limits demo users (users with a demo_usage row)."""
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from errors import ApiError
from fastapi import Request, status
from langchain_core.callbacks import BaseCallbackHandler

import database
from demo.guards import demo_mode_enabled
from repositories.demo_log_repo import DemoLogRepository
from repositories.demo_repo import DemoRepository

_repo = DemoRepository()
_log_repo = DemoLogRepository()
_DAY_TIMEZONE = ZoneInfo("America/New_York")
_CLONE_HINT = "Clone the repo to keep going."


@dataclass(frozen=True)
class Limits:
    max_questions: int
    max_tokens_per_user: int
    daily_token_budget: int
    max_message_chars: int
    max_transactions: int
    max_transaction_amount: int
    starts_per_ip_per_hour: int


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def get_limits() -> Limits:
    """Read from the environment on every call, so tests and deploys can change them."""
    return Limits(
        max_questions=_int_env("DEMO_MAX_QUESTIONS", 20),
        max_tokens_per_user=_int_env("DEMO_MAX_TOKENS_PER_USER", 100_000),
        daily_token_budget=_int_env("DEMO_DAILY_TOKEN_BUDGET", 1_000_000),
        max_message_chars=_int_env("DEMO_MAX_MESSAGE_CHARS", 1_000),
        max_transactions=_int_env("DEMO_MAX_TRANSACTIONS", 50),
        max_transaction_amount=_int_env("DEMO_MAX_TRANSACTION_AMOUNT", 10_000),
        starts_per_ip_per_hour=_int_env("DEMO_STARTS_PER_IP_PER_HOUR", 5),
    )


def today_key() -> str:
    """The current day in America/New_York, which is when the daily budget resets."""
    return datetime.now(_DAY_TIMEZONE).date().isoformat()


def _too_many(message: str, code: str) -> ApiError:
    return ApiError(status.HTTP_429_TOO_MANY_REQUESTS, message, code)


async def _check_token_budgets(session, usage, limits: Limits) -> None:
    if await _repo.get_daily_tokens(session, today_key()) >= limits.daily_token_budget:
        await _repo.note_limit(session, usage.user_id, "daily_budget")
        raise _too_many(
            "The demo's daily budget has been used up. Please try again tomorrow, "
            "or clone the repo to run the full app yourself.",
            "daily_budget",
        )
    if usage.tokens_used >= limits.max_tokens_per_user:
        await _repo.note_limit(session, usage.user_id, "token_limit")
        raise _too_many(
            f"You've used your {limits.max_tokens_per_user:,} demo tokens. {_CLONE_HINT}",
            "token_limit",
        )


async def check_query_allowed(user_id: str, message: str) -> None:
    """Before /query runs the agent. Counts the question if it is allowed."""
    if not demo_mode_enabled():
        return
    async with database.async_session_maker() as session:
        usage = await _repo.get_usage(session, user_id)
        if usage is None:
            return
        limits = get_limits()
        if len(message) > limits.max_message_chars:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                f"Demo messages are limited to {limits.max_message_chars:,} characters.",
                "message_too_long",
            )
        await _check_token_budgets(session, usage, limits)
        if not await _repo.try_increment(session, user_id, "questions_used", limits.max_questions):
            await _repo.note_limit(session, user_id, "question_limit")
            raise _too_many(
                f"You've used all {limits.max_questions} demo questions. {_CLONE_HINT}",
                "question_limit",
            )


async def refund_question(user_id: str) -> None:
    """Give back the question check_query_allowed counted, because the run failed on our side."""
    if not demo_mode_enabled():
        return
    async with database.async_session_maker() as session:
        await _repo.decrement(session, user_id, "questions_used")


async def check_resume_allowed(user_id: str) -> None:
    """Before /query/{id}/resume runs the agent. Resuming is not a new question."""
    if not demo_mode_enabled():
        return
    async with database.async_session_maker() as session:
        usage = await _repo.get_usage(session, user_id)
        if usage is not None:
            await _check_token_budgets(session, usage, get_limits())


async def check_transaction_allowed(user_id: str, amount) -> None:
    """Before a transaction is added (dashboard or chat). Counts it if it is allowed."""
    if not demo_mode_enabled():
        return
    async with database.async_session_maker() as session:
        if await _repo.get_usage(session, user_id) is None:
            return
        limits = get_limits()
        if amount > limits.max_transaction_amount:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                f"Demo transactions are limited to ${limits.max_transaction_amount:,}.",
                "transaction_amount_limit",
            )
        if not await _repo.try_increment(
            session, user_id, "transactions_added", limits.max_transactions
        ):
            raise _too_many(
                f"You've added all {limits.max_transactions} demo transactions. {_CLONE_HINT}",
                "transaction_limit",
            )


def client_ip(request: Request) -> str:
    """The caller's IP; behind a proxy (Render) it is the first X-Forwarded-For entry."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def check_start_allowed(request: Request) -> None:
    """Before /demo/start creates a user. Counts the call if it is allowed."""
    if not demo_mode_enabled():
        return
    ip = client_ip(request)
    now = datetime.utcnow()
    async with database.async_session_maker() as session:
        await _repo.delete_starts_before(session, now - timedelta(hours=1))
        limit = get_limits().starts_per_ip_per_hour
        if await _repo.count_recent_starts(session, ip, now - timedelta(hours=1)) >= limit:
            await _log_repo.add_refused_start(session, ip, "demo_start_limit")
            raise _too_many(
                "Too many demo sessions from your network. Please try again in an hour.",
                "demo_start_limit",
            )
        await _repo.add_start(session, ip, now)


class TokenUsageCollector(BaseCallbackHandler):
    """Adds up the tokens Gemini reports on every model call of one agent run."""

    run_inline = True

    def __init__(self) -> None:
        self.total_tokens = 0

    def add(self, tokens: int) -> None:
        """For model calls that don't go through LangChain (the Decisions API guard)."""
        self.total_tokens += int(tokens or 0)

    def on_llm_end(self, response, **kwargs) -> None:
        usage = (response.llm_output or {}).get("token_usage") or {}
        self.total_tokens += int(usage.get("total_tokens") or 0)


def new_usage_collector() -> TokenUsageCollector | None:
    return TokenUsageCollector() if demo_mode_enabled() else None


async def record_usage(user_id: str, collector: TokenUsageCollector | None) -> None:
    """After an agent run: add its tokens to the user's total and to today's global total."""
    if collector is None or collector.total_tokens <= 0:
        return
    async with database.async_session_maker() as session:
        if await _repo.add_user_tokens(session, user_id, collector.total_tokens):
            await _repo.add_daily_tokens(session, today_key(), collector.total_tokens)
