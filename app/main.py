"""FastAPI application entrypoint for CodeCrak AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api import export, health, review
from app.core.config import settings
from app.models.database import init_db

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle hook."""
    # ── Startup ──
    settings.ensure_dirs()
    await init_db()
    logging.getLogger(__name__).info("CodeCrak AI ready 🚀")
    yield
    # ── Shutdown ──


app = FastAPI(
    title="CodeCrak AI",
    description="AI-powered code review & bug detection agent.",
    version="1.0.0",
    lifespan=lifespan,
)

# ── CORS ────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routes ──────────────────────────────────────────────────
app.include_router(health.router, tags=["Health"])
app.include_router(review.router, prefix="/api", tags=["Review"])
app.include_router(export.router, prefix="/api", tags=["Export"])


# ── Frontend ────────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def serve_root():
    """Serve the main UI."""
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Return an empty response for browser favicon requests."""
    return Response(status_code=204)


app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
