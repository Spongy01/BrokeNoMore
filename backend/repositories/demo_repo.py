from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models import DemoDailyUsage, DemoSession, DemoStart, DemoUsage

# Columns of DemoUsage that can be counted up against a limit
_COUNTERS = {
    "questions_used": DemoUsage.questions_used,
    "transactions_added": DemoUsage.transactions_added,
}


class DemoRepository:

    async def record(self, session: AsyncSession, user_id: str) -> None:
        session.add(DemoSession(user_id=user_id))
        session.add(DemoUsage(user_id=user_id))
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
        await session.commit()
        return result.rowcount == 1

    async def add_user_tokens(self, session: AsyncSession, user_id: str, tokens: int) -> bool:
        """Returns False if user_id is not a demo user (nothing is recorded)."""
        result = await session.execute(
            update(DemoUsage)
            .where(DemoUsage.user_id == user_id)
            .values(tokens_used=DemoUsage.tokens_used + tokens)
        )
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

    async def delete_starts_before(self, session: AsyncSession, before: datetime) -> None:
        await session.execute(delete(DemoStart).where(DemoStart.created_at < before))
        await session.commit()
