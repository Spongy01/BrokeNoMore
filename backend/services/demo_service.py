import secrets

from sqlalchemy.ext.asyncio import AsyncSession

from auth import create_access_token
from demo.seed import seed_demo_data
from repositories.demo_repo import DemoRepository
from services.user_service import UserService

DEMO_TOKEN_LIFETIME_SECONDS = 6 * 60 * 60

_repo = DemoRepository()
_users = UserService()


class DemoService:

    async def start(self, session: AsyncSession) -> str:
        """Create a throwaway demo user with seeded data and return an access token for it."""
        # Random email, and a random password that is never shown to anyone
        email = f"demo-{secrets.token_hex(6)}@demo.local"
        user = await _users.register(session, email, secrets.token_urlsafe(32))
        await _repo.record(session, user.id)
        await seed_demo_data(session, user.id)
        return create_access_token(user.id, expires_in=DEMO_TOKEN_LIFETIME_SECONDS)
