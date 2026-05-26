"""SQLAlchemy async database setup with SQLite."""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# ── Engine & Session ────────────────────────────────────────────

engine = create_async_engine(
    settings.database_url,
    echo=False,
    connect_args={"check_same_thread": False},  # SQLite specific
)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# ── Base ────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ── Review Table ────────────────────────────────────────────────

class ReviewRecord(Base):
    """Stores completed code reviews for history tracking."""
    __tablename__ = "reviews"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_type = Column(String(20), nullable=False)  # code_paste, file_upload, github_pr
    language = Column(String(20), nullable=False)
    filename = Column(String(255), nullable=True)
    code_snippet = Column(Text, nullable=True)         # first 500 chars for preview
    findings_json = Column(Text, nullable=False)       # full JSON of findings
    finding_count = Column(Integer, default=0)
    critical_count = Column(Integer, default=0)
    health_score = Column(Integer, default=100)
    summary = Column(Text, default="")
    stats_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)


# ── Helpers ─────────────────────────────────────────────────────

async def init_db() -> None:
    """Create all tables if they don't exist."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db() -> AsyncSession:
    """Yield an async database session."""
    async with async_session() as session:
        yield session
