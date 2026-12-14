"""Reads and retention for the demo usage log (see models.DemoUsageLog). The log rows themselves
are written by DemoRepository, in the same transaction as the counters they mirror."""
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import DemoUsageLog


class DemoLogRepository:

    async def add_refused_start(self, session: AsyncSession, ip: str, code: str) -> None:
        """A /demo/start call that was turned away: one row, no user."""
        session.add(
            DemoUsageLog(
                user_id=None,
                started_at=datetime.now(timezone.utc).replace(tzinfo=None),
                ip=ip,
                limit_hit=code,
                refused=True,
            )
        )
        await session.commit()

    async def between(
        self, session: AsyncSession, start: datetime, end: datetime
    ) -> list[DemoUsageLog]:
        """Rows with start <= started_at < end (naive UTC), oldest first."""
        result = await session.execute(
            select(DemoUsageLog)
            .where(DemoUsageLog.started_at >= start, DemoUsageLog.started_at < end)
            .order_by(DemoUsageLog.started_at, DemoUsageLog.id)
        )
        return list(result.scalars().all())

    async def delete_before(self, session: AsyncSession, before: datetime) -> int:
        result = await session.execute(delete(DemoUsageLog).where(DemoUsageLog.started_at < before))
        await session.commit()
        return result.rowcount
