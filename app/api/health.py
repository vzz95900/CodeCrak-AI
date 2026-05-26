"""Health check endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter()


@router.get("/health")
async def health_check():
    """Return service health status."""
    return {
        "status": "healthy",
        "version": "1.0.0",
        "service": "CodeCrak AI",
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
    }
