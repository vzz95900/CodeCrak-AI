"""Pydantic schemas for API request / response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


# ── Enums ───────────────────────────────────────────────────────

class FindingCategory(str, Enum):
    BUG = "BUG"
    SECURITY = "SECURITY"
    PERFORMANCE = "PERFORMANCE"
    STYLE = "STYLE"
    SUGGESTION = "SUGGESTION"


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class SourceType(str, Enum):
    CODE_PASTE = "code_paste"
    FILE_UPLOAD = "file_upload"
    GITHUB_PR = "github_pr"


class SupportedLanguage(str, Enum):
    PYTHON = "python"
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"
    JAVA = "java"
    CPP = "cpp"
    UNKNOWN = "unknown"


# ── Request Models ──────────────────────────────────────────────

class CodeReviewRequest(BaseModel):
    """Raw code paste for review."""
    code: str = Field(..., min_length=1, description="Source code to review")
    language: Optional[str] = Field(None, description="Language hint (auto-detected if empty)")
    filename: Optional[str] = Field(None, description="Optional filename for context")


class GitHubReviewRequest(BaseModel):
    """GitHub PR URL for review."""
    pr_url: str = Field(..., description="Full GitHub PR URL, e.g. https://github.com/owner/repo/pull/123")


# ── Finding Model ──────────────────────────────────────────────

class ReviewFinding(BaseModel):
    """A single issue found during review."""
    category: FindingCategory
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score 0-1")
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    title: str = Field(..., description="Short title for the finding")
    message: str = Field(..., description="Detailed explanation of the issue")
    suggested_fix: Optional[str] = Field(None, description="Code fix suggestion")
    source: str = Field(default="llm", description="ast or llm — origin of this finding")


# ── Response Models ─────────────────────────────────────────────

class ReviewResult(BaseModel):
    """Full review result returned to the client."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_type: SourceType
    language: str
    filename: Optional[str] = None
    code: str
    highlighted_lines: List[str] = Field(default_factory=list, description="Per-line syntax-highlighted HTML")
    diff_patch: Optional[str] = Field(None, description="Raw diff/patch text for GitHub PRs")
    findings: List[ReviewFinding] = []
    health_score: int = Field(ge=0, le=100, description="Code health score 0-100")
    summary: str = ""
    warnings: List[str] = Field(default_factory=list, description="Warnings to display to the user")
    stats: dict = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


class ReviewListItem(BaseModel):
    """Lightweight review for history listing."""
    id: str
    source_type: str
    language: str
    filename: Optional[str] = None
    health_score: int
    finding_count: int
    critical_count: int
    summary: str
    created_at: str
