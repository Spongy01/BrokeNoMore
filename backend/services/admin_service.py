"""The admin view of demo usage: today's budget, starts, IPs and sessions, built from the demo
usage log (models.DemoUsageLog). A "day" is a day in America/New_York, the same day the daily
token budget is counted in (demo.limits.today_key)."""
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from demo.limits import _DAY_TIMEZONE, get_limits, today_key
from models import DemoUsageLog
from repositories.demo_log_repo import DemoLogRepository
from repositories.demo_repo import DemoRepository
from schemas import (
    AdminDailyBudget,
    AdminDayLine,
    AdminDemoUsageResponse,
    AdminSessionRow,
)

_log_repo = DemoLogRepository()
_repo = DemoRepository()

MAX_SESSIONS_LISTED = 1000
_UTC = timezone.utc


def _day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    """Start and end of a New York day, as naive UTC (how the database stores times)."""
    start = datetime.combine(day, time.min, tzinfo=_DAY_TIMEZONE)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=_DAY_TIMEZONE)
    return start.astimezone(_UTC).replace(tzinfo=None), end.astimezone(_UTC).replace(tzinfo=None)


def _day_of(started_at: datetime) -> date:
    return started_at.replace(tzinfo=_UTC).astimezone(_DAY_TIMEZONE).date()


def _line(day: date, rows: list[DemoUsageLog], daily_tokens: int) -> AdminDayLine:
    return AdminDayLine(
        date=day,
        # the daily total is the one the budget uses; it is deleted after 7 days, the log after 30
        tokens_used=daily_tokens or sum(r.tokens for r in rows),
        starts=sum(1 for r in rows if not r.refused),
        refused_starts=sum(1 for r in rows if r.refused),
        distinct_ips=len({r.ip for r in rows}),
        questions=sum(r.questions for r in rows),
    )


class AdminService:

    async def demo_usage(self, session: AsyncSession, day: date | None) -> AdminDemoUsageResponse:
        today = date.fromisoformat(today_key())
        day = day or today

        # Today and the 6 days before, in one query
        window_start, _ = _day_bounds_utc(today - timedelta(days=6))
        _, window_end = _day_bounds_utc(today)
        day_start, day_end = _day_bounds_utc(day)
        recent = await _log_repo.between(session, min(window_start, day_start), max(window_end, day_end))
        by_day: dict[date, list[DemoUsageLog]] = {}
        for row in recent:
            by_day.setdefault(_day_of(row.started_at), []).append(row)

        rows = by_day.get(day, [])
        selected = _line(day, rows, await _repo.get_daily_tokens(session, day.isoformat()))
        budget = get_limits().daily_token_budget

        last_7 = []
        for offset in range(7):
            d = today - timedelta(days=offset)
            last_7.append(_line(d, by_day.get(d, []), await _repo.get_daily_tokens(session, d.isoformat())))

        next_reset = datetime.combine(today + timedelta(days=1), time.min, tzinfo=_DAY_TIMEZONE)
        listed = rows[:MAX_SESSIONS_LISTED]
        return AdminDemoUsageResponse(
            date=day,
            day_timezone=str(_DAY_TIMEZONE),
            daily_budget=AdminDailyBudget(
                tokens_used=selected.tokens_used,
                budget=budget,
                tokens_left=max(0, budget - selected.tokens_used),
                next_reset_at=next_reset,
                reset_timezone=str(_DAY_TIMEZONE),
                reset_note=(
                    "The daily budget is counted per calendar day in America/New_York and starts "
                    "again at midnight there (05:00 UTC in winter, 04:00 UTC in summer)."
                ),
            ),
            starts=selected.starts,
            refused_starts=selected.refused_starts,
            distinct_ips=selected.distinct_ips,
            sessions_total=len(rows),
            sessions_truncated=len(rows) > len(listed),
            sessions=[
                AdminSessionRow(
                    started_at=r.started_at.replace(tzinfo=_UTC),
                    ip=r.ip,
                    questions=r.questions,
                    tokens=r.tokens,
                    limit_hit=r.limit_hit,
                    refused=bool(r.refused),
                )
                for r in listed
            ],
            last_7_days=last_7,
        )
