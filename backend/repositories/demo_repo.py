from sqlalchemy.ext.asyncio import AsyncSession

from models import DemoSession


class DemoRepository:

    async def record(self, session: AsyncSession, user_id: str) -> None:
        session.add(DemoSession(user_id=user_id))
        await session.commit()
