import uuid as uuid_lib

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.sql import func

from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid_lib.uuid4()))
    email = Column(String(255), nullable=False, unique=True, index=True)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    token = Column(String(86), primary_key=True)  # urlsafe_b64(32 bytes) → 43 chars; doubled for safety
    user_id = Column(String(36), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)


class UserThread(Base):
    __tablename__ = "user_threads"

    thread_id = Column(String(64), primary_key=True)
    user_id = Column(String(36), nullable=False, index=True)


class DemoSession(Base):
    __tablename__ = "demo_sessions"

    user_id = Column(String(36), ForeignKey("users.id"), primary_key=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class DemoUsage(Base):
    """Per demo user running totals, checked against the demo limits."""
    __tablename__ = "demo_usage"

    user_id = Column(String(36), ForeignKey("users.id"), primary_key=True)
    questions_used = Column(Integer, nullable=False, default=0)
    tokens_used = Column(Integer, nullable=False, default=0)
    transactions_added = Column(Integer, nullable=False, default=0)


class DemoDailyUsage(Base):
    """Tokens used across all demo users on one day (America/New_York), YYYY-MM-DD."""
    __tablename__ = "demo_daily_usage"

    day = Column(String(10), primary_key=True)
    tokens_used = Column(Integer, nullable=False, default=0)


class DemoStart(Base):
    """One row per /demo/start call, for the per-IP hourly limit."""
    __tablename__ = "demo_starts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ip = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False)


class DemoUsageLog(Base):
    """One row per demo session (or refused start), kept 30 days. Unlike the demo_usage and
    demo_sessions rows it is NOT deleted when the demo user expires, so it has no foreign key.
    started_at is naive UTC. A refused start has no user_id and refused=True."""
    __tablename__ = "demo_usage_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(36), nullable=True, index=True)
    started_at = Column(DateTime, nullable=False, index=True)
    ip = Column(String(64), nullable=False)
    questions = Column(Integer, nullable=False, default=0)
    tokens = Column(Integer, nullable=False, default=0)
    limit_hit = Column(String(32), nullable=True)  # question_limit, token_limit, daily_budget, demo_start_limit
    refused = Column(Boolean, nullable=False, default=False)


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    transaction_type = Column(String(8), nullable=False)  # "credit" or "debit"
    category = Column(String(64), nullable=False)
    description = Column(Text, nullable=False)
    date = Column(Date, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    source = Column(String(64), nullable=True)  # "Chase Checking", "Discover Credit", or None

    __table_args__ = (
        Index("ix_transactions_user_id", "user_id"),
    )
