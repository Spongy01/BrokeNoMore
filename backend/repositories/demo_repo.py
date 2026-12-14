from datetime import datetime, timezone

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    DemoDailyUsage,
    DemoSession,
    DemoStart,
    DemoUsage,
    DemoUsageLog,
    PasswordResetToken,
    Transaction,
    User,
    UserThread,
)

# Only accounts with this email ending (and a demo_sessions row) are ever cleaned up
DEMO_EMAIL_SUFFIX = "@demo.local"

# Columns of DemoUsage that can be counted up against a limit
_COUNTERS = {
    "questions_used": DemoUsage.questions_used,
    "transactions_added": DemoUsage.transactions_added,
}


class DemoRepository:

    async def record(self, session: AsyncSession, user_id: str, ip: str = "unknown") -> None:
        session.add(DemoSession(user_id=user_id))
        session.add(DemoUsage(user_id=user_id))
        # The long-lived usage log row; the two rows above are deleted when the user expires
        session.add(
            DemoUsageLog(
                user_id=user_id,
                started_at=datetime.now(timezone.utc).replace(tzinfo=None),
                ip=ip,
            )
        )
        await session.commit()

    async def _log_add(self, session: AsyncSession, user_id: str, column: str, amount: int) -> None:
        """Keep the usage log row in step with the counter (same transaction). Never below 0."""
        field = getattr(DemoUsageLog, column)
        await session.execute(
            update(DemoUsageLog)
            .where(DemoUsageLog.user_id == user_id)
            .values({column: case((field + amount < 0, 0), else_=field + amount)})
        )

    async def note_limit(self, session: AsyncSession, user_id: str, code: str) -> None:
        """Record the first limit this session hit (a later one does not replace it)."""
        await session.execute(
            update(DemoUsageLog)
            .where(DemoUsageLog.user_id == user_id, DemoUsageLog.limit_hit.is_(None))
            .values(limit_hit=code)
        )
        await session.commit()

    async def get_usage(self, session: AsyncSession, user_id: str) -> DemoUsage | None:
        result = await session.execute(select(DemoUsage).where(DemoUsage.user_id == user_id))
        return result.scalar_one_or_none()

    async def try_increment(
        self, session: AsyncSession, user_id: str, counter: str, limit: int
    ) -> bool:
        """Add 1 to a counter only while it is below `limit`. One atomic UPDATE, so two
        concurrent requests cannot both slip past the limit."""
        column = _COUNTERS[counter]
        result = await session.execute(
            update(DemoUsage)
            .where(DemoUsage.user_id == user_id, column < limit)
            .values({counter: column + 1})
        )
        if result.rowcount == 1 and counter == "questions_used":
            await self._log_add(session, user_id, "questions", 1)
        await session.commit()
        return result.rowcount == 1

    async def decrement(self, session: AsyncSession, user_id: str, counter: str) -> None:
        """Take 1 off a counter, never below 0."""
        column = _COUNTERS[counter]
        await session.execute(
            update(DemoUsage)
            .where(DemoUsage.user_id == user_id, column > 0)
            .values({counter: column - 1})
        )
        if counter == "questions_used":
            await self._log_add(session, user_id, "questions", -1)
        await session.commit()

    async def add_user_tokens(self, session: AsyncSession, user_id: str, tokens: int) -> bool:
        """Returns False if user_id is not a demo user (nothing is recorded)."""
        result = await session.execute(
            update(DemoUsage)
            .where(DemoUsage.user_id == user_id)
            .values(tokens_used=DemoUsage.tokens_used + tokens)
        )
        if result.rowcount == 1:
            await self._log_add(session, user_id, "tokens", tokens)
        await session.commit()
        return result.rowcount == 1

    async def get_daily_tokens(self, session: AsyncSession, day: str) -> int:
        result = await session.execute(
            select(DemoDailyUsage.tokens_used).where(DemoDailyUsage.day == day)
        )
        return result.scalar_one_or_none() or 0

    async def add_daily_tokens(self, session: AsyncSession, day: str, tokens: int) -> None:
        stmt = (
            update(DemoDailyUsage)
            .where(DemoDailyUsage.day == day)
            .values(tokens_used=DemoDailyUsage.tokens_used + tokens)
        )
        if (await session.execute(stmt)).rowcount == 0:
            session.add(DemoDailyUsage(day=day, tokens_used=tokens))
            try:
                await session.commit()
                return
            except IntegrityError:  # another request created today's row first
                await session.rollback()
                await session.execute(stmt)
        await session.commit()

    async def count_recent_starts(self, session: AsyncSession, ip: str, since: datetime) -> int:
        result = await session.execute(
            select(func.count()).select_from(DemoStart).where(
                DemoStart.ip == ip, DemoStart.created_at >= since
            )
        )
        return result.scalar_one()

    async def add_start(self, session: AsyncSession, ip: str, now: datetime) -> None:
        session.add(DemoStart(ip=ip, created_at=now))
        await session.commit()

    async def delete_starts_before(self, session: AsyncSession, before: datetime) -> int:
        result = await session.execute(delete(DemoStart).where(DemoStart.created_at < before))
        await session.commit()
        return result.rowcount

    # --- cleanup of old demo users ---

    async def expired_demo_user_ids(self, session: AsyncSession, created_before: datetime) -> list[str]:
        """Demo users whose session is older than the cutoff. A user is only returned if it has a
        demo_sessions row AND an @demo.local email, so a real account can never match."""
        result = await session.execute(
            select(DemoSession.user_id)
            .join(User, User.id == DemoSession.user_id)
            .where(
                DemoSession.created_at < created_before,
                User.email.endswith(DEMO_EMAIL_SUFFIX),
            )
        )
        return list(result.scalars().all())

    async def thread_ids_for_user(self, session: AsyncSession, user_id: str) -> list[str]:
        result = await session.execute(select(UserThread.thread_id).where(UserThread.user_id == user_id))
        return list(result.scalars().all())

    async def delete_demo_user(self, session: AsyncSession, user_id: str) -> dict[str, int]:
        """Delete one demo user and their rows in one transaction, children before the user (the
        demo_usage and demo_sessions rows have foreign keys to users). Raises, and deletes
        nothing, if the user is not a demo user."""
        is_demo = await session.execute(
            select(User.id)
            .join(DemoSession, DemoSession.user_id == User.id)
            .where(User.id == user_id, User.email.endswith(DEMO_EMAIL_SUFFIX))
        )
        if is_demo.scalar_one_or_none() is None:
            raise ValueError(f"{user_id} is not a demo user; refusing to delete it")

        counts = {}
        for name, stmt in (
            ("threads", delete(UserThread).where(UserThread.user_id == user_id)),
            ("transactions", delete(Transaction).where(Transaction.user_id == user_id)),
            ("reset_tokens", delete(PasswordResetToken).where(PasswordResetToken.user_id == user_id)),
            ("usage", delete(DemoUsage).where(DemoUsage.user_id == user_id)),
            ("sessions", delete(DemoSession).where(DemoSession.user_id == user_id)),
            ("users", delete(User).where(User.id == user_id, User.email.endswith(DEMO_EMAIL_SUFFIX))),
        ):
            counts[name] = (await session.execute(stmt)).rowcount
        await session.commit()
        return counts

    async def delete_daily_usage_before(self, session: AsyncSession, day: str) -> int:
        """Delete daily token totals for days before `day` (YYYY-MM-DD sorts as text)."""
        result = await session.execute(delete(DemoDailyUsage).where(DemoDailyUsage.day < day))
        await session.commit()
        return result.rowcount
