from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from schemas import TokenResponse
from services.demo_service import DemoService

router = APIRouter(prefix="/demo", tags=["demo"])
_service = DemoService()


@router.post("/start", response_model=TokenResponse)
async def start_demo(session: AsyncSession = Depends(get_db)):
    token = await _service.start(session)
    return TokenResponse(access_token=token)
