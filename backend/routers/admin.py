import hmac
import os
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from errors import ApiError
from schemas import AdminDemoUsageResponse
from services.admin_service import AdminService

router = APIRouter(prefix="/admin", tags=["admin"])
_service = AdminService()


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """ADMIN_TOKEN (env, read on every call) must be sent in the X-Admin-Token header. With no
    ADMIN_TOKEN set the endpoints do not exist as far as callers can tell (404)."""
    expected = os.getenv("ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    # constant-time comparison, so the response time does not reveal how much of a guess matched
    if not hmac.compare_digest((x_admin_token or "").encode(), expected.encode()):
        raise ApiError(401, "Invalid or missing admin token", "invalid_admin_token")


@router.get("/demo-usage", response_model=AdminDemoUsageResponse, dependencies=[Depends(require_admin)])
async def demo_usage(
    date: date | None = Query(default=None, description="YYYY-MM-DD, a day in America/New_York. Default: today"),
    session: AsyncSession = Depends(get_db),
):
    return await _service.demo_usage(session, date)
