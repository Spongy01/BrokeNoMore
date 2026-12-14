from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from categories import CATEGORIES


# ---------------------------------------------------------------------------
# Auth schemas
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    created_at: datetime


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


# ---------------------------------------------------------------------------
# Transaction schemas
# ---------------------------------------------------------------------------

class TransactionInput(BaseModel):
    """Router-layer input — no user_id (injected from JWT)."""
    amount: Decimal
    transaction_type: str
    category: str
    description: str
    date: date
    source: str | None = None

    @field_validator("transaction_type")
    @classmethod
    def validate_transaction_type(cls, v: str) -> str:
        if v not in ("credit", "debit"):
            raise ValueError("transaction_type must be 'credit' or 'debit'")
        return v

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError(f"category must be one of: {', '.join(CATEGORIES)}")
        return v

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("amount must be greater than 0")
        return v


class TransactionCreate(BaseModel):
    """Internal schema used by service → repo layers (includes user_id)."""
    user_id: str
    amount: Decimal
    transaction_type: str
    category: str
    description: str
    date: date
    source: str | None = None

    @field_validator("transaction_type")
    @classmethod
    def validate_transaction_type(cls, v: str) -> str:
        if v not in ("credit", "debit"):
            raise ValueError("transaction_type must be 'credit' or 'debit'")
        return v


class TransactionResponse(TransactionCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class CsvUploadResponse(BaseModel):
    imported: int
    skipped: int
    skipped_transactions: list[str]


# ---------------------------------------------------------------------------
# Query schemas
# ---------------------------------------------------------------------------

class QueryRequest(BaseModel):
    message: str
    thread_id: str | None = None  # None starts a new conversation
    # The user's IANA time zone, e.g. "America/New_York". Optional; a missing or invalid value
    # falls back to the server date (checked in services/user_today.py, never a 422).
    timezone: str | None = None


class PendingTransaction(BaseModel):
    """A transaction the agent proposed and is waiting for the user to confirm."""
    amount: Decimal
    transaction_type: str
    category: str
    description: str
    date: date
    source: str | None = None


class ToolCallInfo(BaseModel):
    """One tool call the agent made for an answer, as shown in the chat's tool panel."""
    name: str
    arguments: dict[str, Any]
    result_preview: str
    failed: bool
    sql: str | None = None


class QueryResponse(BaseModel):
    response: str
    thread_id: str
    pending_transactions: list[PendingTransaction] | None = None
    tool_calls: list[ToolCallInfo] = []


class DemoStartRequest(BaseModel):
    """Optional body of POST /demo/start."""
    # The visitor's IANA time zone; the sample data ends on their today. A missing or invalid
    # value falls back to the server date (checked in services/user_today.py, never a 422).
    timezone: str | None = None


class DemoUsageResponse(BaseModel):
    questions_used: int
    questions_left: int
    tokens_used: int
    tokens_left: int
    max_questions: int
    max_tokens: int


class AdminSessionRow(BaseModel):
    started_at: datetime  # UTC
    ip: str
    questions: int
    tokens: int
    limit_hit: str | None  # question_limit, token_limit, daily_budget or demo_start_limit
    refused: bool  # a /demo/start call that was turned away (no session was created)


class AdminDailyBudget(BaseModel):
    tokens_used: int
    budget: int  # DEMO_DAILY_TOKEN_BUDGET
    tokens_left: int
    next_reset_at: datetime  # the next midnight in reset_timezone, with its UTC offset
    reset_timezone: str
    reset_note: str


class AdminDayLine(BaseModel):
    date: date
    tokens_used: int
    starts: int
    refused_starts: int
    distinct_ips: int
    questions: int


class AdminDemoUsageResponse(BaseModel):
    date: date  # the day the numbers are for (a day in day_timezone)
    day_timezone: str
    daily_budget: AdminDailyBudget
    starts: int
    refused_starts: int
    distinct_ips: int
    sessions_total: int
    sessions_truncated: bool
    sessions: list[AdminSessionRow]
    last_7_days: list[AdminDayLine]  # today and the 6 days before, newest first


class ResumeRequest(BaseModel):
    approved: bool
    timezone: str | None = None  # same as QueryRequest.timezone


class ThreadMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    tool_calls: list[ToolCallInfo] = []


class ThreadHistoryResponse(BaseModel):
    messages: list[ThreadMessage]
    pending_transactions: list[PendingTransaction] | None = None
