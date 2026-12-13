from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_db
from demo.limits import check_query_allowed, check_resume_allowed, refund_question
from models import User
from schemas import QueryRequest, QueryResponse, ResumeRequest, ThreadHistoryResponse
from services.agent_service import get_thread_history, resume_agent, run_agent
from services.thread_service import ThreadService

router = APIRouter(prefix="/query", tags=["query"])
_thread_service = ThreadService()


@router.post("", response_model=QueryResponse)
async def query(
    data: QueryRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> QueryResponse:
    user_id = current_user.id

    if data.thread_id:
        # Reject if thread belongs to a different user
        await _thread_service.validate_access(session, data.thread_id, user_id)
        thread_id = data.thread_id
    else:
        thread_id = str(uuid4())

    await check_query_allowed(user_id, data.message)
    try:
        text, thread_id, _, pending, tool_calls = await run_agent(
            user_id=user_id,
            message=data.message,
            thread_id=thread_id,
            timezone=data.timezone,
        )
    except HTTPException:
        raise
    except Exception:
        # A Gemini or server failure is not the visitor's fault: it must not use up a demo question.
        # (The error itself is turned into a friendly JSON response by errors.py.)
        await refund_question(user_id)
        raise

    # Persist new thread → owner mapping (no-op if already registered)
    await _thread_service.register(session, thread_id, user_id)

    return QueryResponse(
        response=text, thread_id=thread_id, pending_transactions=pending, tool_calls=tool_calls
    )


@router.get("/{thread_id}/messages", response_model=ThreadHistoryResponse)
async def thread_messages(
    thread_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ThreadHistoryResponse:
    await _thread_service.validate_access(session, thread_id, current_user.id)
    return await get_thread_history(thread_id)


@router.post("/{thread_id}/resume", response_model=QueryResponse)
async def resume(
    thread_id: str,
    data: ResumeRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> QueryResponse:
    await _thread_service.validate_access(session, thread_id, current_user.id)
    await check_resume_allowed(current_user.id)
    text, thread_id, _, pending, tool_calls = await resume_agent(
        user_id=current_user.id,
        thread_id=thread_id,
        approved=data.approved,
        timezone=data.timezone,
    )
    return QueryResponse(
        response=text, thread_id=thread_id, pending_transactions=pending, tool_calls=tool_calls
    )
