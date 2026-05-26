"""Review API endpoints — the core routes for code analysis."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncGenerator, List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select, desc

from app.models.database import ReviewRecord, async_session
from app.models.schemas import (
    CodeReviewRequest,
    GitHubReviewRequest,
    ReviewFinding,
    ReviewListItem,
    ReviewResult,
    SourceType,
    SupportedLanguage,
)
from app.services import ast_analyzer, github_client, language_detector, report_generator
from app.services import llm_reviewer

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Helpers ─────────────────────────────────────────────────────

async def _save_review(result: ReviewResult) -> None:
    """Persist a review result to the database."""
    try:
        async with async_session() as session:
            record = ReviewRecord(
                id=result.id,
                source_type=result.source_type.value,
                language=result.language,
                filename=result.filename,
                code_snippet=result.code[:500] if result.code else "",
                findings_json=json.dumps([f.model_dump() for f in result.findings]),
                finding_count=len(result.findings),
                critical_count=result.stats.get("critical_count", 0),
                health_score=result.health_score,
                summary=result.summary,
                stats_json=json.dumps(result.stats),
            )
            session.add(record)
            await session.commit()
            logger.info(f"Review {result.id} saved to database")
    except Exception as e:
        logger.error(f"Failed to save review: {e}")


async def _run_pipeline(
    code: str,
    source_type: SourceType,
    language_hint: str | None = None,
    filename: str | None = None,
    diff_patch: str | None = None,
) -> ReviewResult:
    """Execute the full review pipeline: detect → AST → LLM → report."""
    warnings = []

    # 1. Detect language
    lang = language_detector.detect_language(code, filename=filename, language_hint=language_hint)

    # 2. AST analysis
    ast_findings = ast_analyzer.analyze(code, lang)

    # 3. LLM review
    llm_findings = []
    try:
        llm_findings = await llm_reviewer.review(code, lang, ast_findings)
    except Exception as e:
        logger.error(f"LLM review failed: {e}")
        err_msg = str(e)
        if "API key" in err_msg or "api_key" in err_msg.lower() or "providers failed" in err_msg.lower():
            warnings.append("⚠️ LLM review skipped — no valid API key configured. Only AST results shown. Add GEMINI_API_KEY to .env for full AI review.")
        else:
            warnings.append(f"⚠️ LLM review failed: {err_msg[:120]}. Showing AST-only results.")

    # 4. Generate report (now includes syntax highlighting)
    result = report_generator.generate(
        code=code,
        language=lang,
        source_type=source_type,
        ast_findings=ast_findings,
        llm_findings=llm_findings,
        filename=filename,
        diff_patch=diff_patch,
    )
    result.warnings = warnings

    # 5. Save to DB
    await _save_review(result)

    return result


# ── Streaming SSE Helper ────────────────────────────────────────

async def _stream_pipeline(
    code: str,
    source_type: SourceType,
    language_hint: str | None = None,
    filename: str | None = None,
) -> AsyncGenerator[str, None]:
    """Stream review pipeline progress via Server-Sent Events."""

    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n"

    # 1. Language detection
    yield sse("status", {"stage": "detecting", "message": "Detecting language..."})
    lang = language_detector.detect_language(code, filename=filename, language_hint=language_hint)
    yield sse("status", {"stage": "detected", "message": f"Language: {lang.value}", "language": lang.value})

    # 2. AST analysis
    yield sse("status", {"stage": "ast", "message": "Running AST analysis..."})
    ast_findings = ast_analyzer.analyze(code, lang)
    yield sse("ast_complete", {
        "count": len(ast_findings),
        "findings": [f.model_dump() for f in ast_findings],
    })

    # 3. LLM review
    yield sse("status", {"stage": "llm", "message": "Running AI deep review..."})
    llm_findings = []
    warnings = []
    try:
        llm_findings = await llm_reviewer.review(code, lang, ast_findings)
    except Exception as e:
        logger.error(f"LLM review failed: {e}")
        err_msg = str(e)
        if "API key" in err_msg or "api_key" in err_msg.lower() or "providers failed" in err_msg.lower():
            warnings.append("⚠️ LLM review skipped — no valid API key configured. Only AST results shown. Add GEMINI_API_KEY to .env for full AI review.")
        else:
            warnings.append(f"⚠️ LLM review failed: {err_msg[:120]}. Showing AST-only results.")
        yield sse("status", {"stage": "llm_error", "message": warnings[-1]})

    yield sse("llm_complete", {
        "count": len(llm_findings),
        "findings": [f.model_dump() for f in llm_findings],
    })

    # 4. Report generation
    yield sse("status", {"stage": "report", "message": "Generating report..."})
    result = report_generator.generate(
        code=code,
        language=lang,
        source_type=source_type,
        ast_findings=ast_findings,
        llm_findings=llm_findings,
        filename=filename,
    )
    result.warnings = warnings

    await _save_review(result)

    # 5. Final result
    yield sse("complete", result.model_dump())
    yield sse("done", {"message": "Review complete!"})


# ── Endpoints ───────────────────────────────────────────────────

@router.post("/review/code", response_model=ReviewResult)
async def review_code(request: CodeReviewRequest):
    """Review raw pasted code."""
    logger.info(f"Code review request: {len(request.code)} chars, hint={request.language}")
    return await _run_pipeline(
        code=request.code,
        source_type=SourceType.CODE_PASTE,
        language_hint=request.language,
        filename=request.filename,
    )


@router.post("/review/file", response_model=ReviewResult)
async def review_file(
    file: UploadFile = File(...),
    language: str | None = Form(None),
):
    """Review an uploaded code file."""
    content = await file.read()
    try:
        code = content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File is not valid UTF-8 text")

    if not code.strip():
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    logger.info(f"File review: {file.filename} ({len(code)} chars)")
    return await _run_pipeline(
        code=code,
        source_type=SourceType.FILE_UPLOAD,
        language_hint=language,
        filename=file.filename,
    )


@router.post("/review/github", response_model=None)
async def review_github_pr(request: GitHubReviewRequest):
    """Review a GitHub Pull Request by URL."""
    logger.info(f"GitHub PR review: {request.pr_url}")

    try:
        pr_info = await github_client.fetch_pr(request.pr_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch PR from GitHub: {e}")

    # Review each file with content
    results: List[ReviewResult] = []
    patches: List[str] = []
    for pr_file in pr_info.files:
        if pr_file.status == "removed" or not pr_file.content:
            continue

        code = pr_file.content
        if len(code.strip()) < 5:
            continue

        result = await _run_pipeline(
            code=code,
            source_type=SourceType.GITHUB_PR,
            filename=pr_file.filename,
            diff_patch=pr_file.patch,
        )
        results.append(result)
        if pr_file.patch:
            patches.append(f"--- {pr_file.filename} ---\n{pr_file.patch}")

    if not results:
        raise HTTPException(status_code=400, detail="No reviewable files found in this PR")

    # If single file, return directly; otherwise merge
    if len(results) == 1:
        return results[0]

    # Merge multiple file reviews into one combined result
    all_findings = []
    total_health = 0
    all_code_parts = []
    all_highlighted = []
    all_stats = {"by_category": {}, "by_severity": {}, "total": 0, "critical_count": 0, "high_count": 0}

    for r in results:
        for f in r.findings:
            f.title = f"[{r.filename}] {f.title}"
            all_findings.append(f)
        total_health += r.health_score
        all_code_parts.append(f"// ═══ {r.filename} ═══\n{r.code}")
        all_highlighted.extend(r.highlighted_lines)
        for cat, count in r.stats.get("by_category", {}).items():
            all_stats["by_category"][cat] = all_stats["by_category"].get(cat, 0) + count
        for sev, count in r.stats.get("by_severity", {}).items():
            all_stats["by_severity"][sev] = all_stats["by_severity"].get(sev, 0) + count

    all_stats["total"] = len(all_findings)
    all_stats["critical_count"] = all_stats["by_severity"].get("CRITICAL", 0)
    all_stats["high_count"] = all_stats["by_severity"].get("HIGH", 0)
    avg_health = total_health // len(results) if results else 100

    combined = ReviewResult(
        source_type=SourceType.GITHUB_PR,
        language="multi",
        filename=f"{pr_info.owner}/{pr_info.repo}#{pr_info.pr_number}",
        code="\n\n".join(all_code_parts),
        highlighted_lines=all_highlighted,
        diff_patch="\n\n".join(patches) if patches else None,
        findings=all_findings,
        health_score=avg_health,
        summary=f"Reviewed {len(results)} files from PR #{pr_info.pr_number}: {pr_info.title}. Found {len(all_findings)} issues across {len(results)} files.",
        stats=all_stats,
    )

    await _save_review(combined)
    return combined


# ── Streaming Endpoint ──────────────────────────────────────────

@router.post("/review/stream")
async def review_stream(request: CodeReviewRequest):
    """Stream a code review via Server-Sent Events for real-time progress."""
    logger.info(f"Streaming review: {len(request.code)} chars")
    return StreamingResponse(
        _stream_pipeline(
            code=request.code,
            source_type=SourceType.CODE_PASTE,
            language_hint=request.language,
            filename=request.filename,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── History Endpoints ───────────────────────────────────────────

@router.get("/reviews", response_model=List[ReviewListItem])
async def list_reviews(limit: int = 20, offset: int = 0):
    """List past reviews for the history view."""
    async with async_session() as session:
        stmt = (
            select(ReviewRecord)
            .order_by(desc(ReviewRecord.created_at))
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(stmt)
        records = result.scalars().all()

    return [
        ReviewListItem(
            id=r.id,
            source_type=r.source_type,
            language=r.language,
            filename=r.filename,
            health_score=r.health_score,
            finding_count=r.finding_count,
            critical_count=r.critical_count,
            summary=r.summary,
            created_at=r.created_at.isoformat() if r.created_at else "",
        )
        for r in records
    ]


@router.get("/reviews/{review_id}", response_model=ReviewResult)
async def get_review(review_id: str):
    """Get a single review by ID."""
    async with async_session() as session:
        stmt = select(ReviewRecord).where(ReviewRecord.id == review_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()

    if not record:
        raise HTTPException(status_code=404, detail="Review not found")

    findings = []
    try:
        raw = json.loads(record.findings_json)
        findings = [ReviewFinding(**f) for f in raw]
    except Exception:
        pass

    stats = {}
    try:
        stats = json.loads(record.stats_json)
    except Exception:
        pass

    return ReviewResult(
        id=record.id,
        source_type=SourceType(record.source_type),
        language=record.language,
        filename=record.filename,
        code=record.code_snippet or "",
        findings=findings,
        health_score=record.health_score,
        summary=record.summary,
        stats=stats,
        created_at=record.created_at.isoformat() if record.created_at else "",
    )
