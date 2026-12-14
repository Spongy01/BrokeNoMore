import secrets

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth import create_access_token
from demo.limits import get_limits
from demo.seed import seed_demo_data
from schemas import DemoUsageResponse
from repositories.demo_repo import DemoRepository
from services.user_service import UserService
from services.user_today import user_today

DEMO_TOKEN_LIFETIME_SECONDS = 6 * 60 * 60

_repo = DemoRepository()
_users = UserService()


class DemoService:

    async def start(
        self, session: AsyncSession, timezone: str | None = None, ip: str = "unknown"
    ) -> str:
        """Create a throwaway demo user with seeded data and return an access token for it.
        The sample data ends on the visitor's today (the server's date if the zone is unusable)."""
        # Random email, and a random password that is never shown to anyone
        email = f"demo-{secrets.token_hex(6)}@demo.local"
        user = await _users.register(session, email, secrets.token_urlsafe(32))
        await _repo.record(session, user.id, ip)
        await seed_demo_data(session, user.id, user_today(timezone))
        return create_access_token(user.id, expires_in=DEMO_TOKEN_LIFETIME_SECONDS)

    async def usage(self, session: AsyncSession, user_id: str) -> DemoUsageResponse:
        row = await _repo.get_usage(session, user_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not a demo user")
        limits = get_limits()
        return DemoUsageResponse(
            questions_used=row.questions_used,
            questions_left=max(0, limits.max_questions - row.questions_used),
            tokens_used=row.tokens_used,
            tokens_left=max(0, limits.max_tokens_per_user - row.tokens_used),
            max_questions=limits.max_questions,
            max_tokens=limits.max_tokens_per_user,
        )
