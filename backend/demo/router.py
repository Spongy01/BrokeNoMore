from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_db
from demo.limits import check_start_allowed, client_ip
from models import User
from schemas import DemoStartRequest, DemoUsageResponse, TokenResponse
from services.demo_service import DemoService

router = APIRouter(prefix="/demo", tags=["demo"])
_service = DemoService()


@router.post("/start", response_model=TokenResponse)
async def start_demo(
    request: Request,
    data: DemoStartRequest | None = None,  # a body is optional, so older clients still work
    session: AsyncSession = Depends(get_db),
):
    await check_start_allowed(request)
    token = await _service.start(session, data.timezone if data else None, client_ip(request))
    return TokenResponse(access_token=token)


@router.get("/usage", response_model=DemoUsageResponse)
async def demo_usage(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    return await _service.usage(session, current_user.id)
