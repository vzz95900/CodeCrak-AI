"""Report generator — merges AST + LLM findings, scores code health."""

from __future__ import annotations

import logging
from typing import List

from app.models.schemas import (
    FindingCategory,
    ReviewFinding,
    ReviewResult,
    Severity,
    SourceType,
    SupportedLanguage,
)

logger = logging.getLogger(__name__)

# Severity deduction weights for health score
SEVERITY_WEIGHT = {
    Severity.CRITICAL: 20,
    Severity.HIGH: 10,
    Severity.MEDIUM: 5,
    Severity.LOW: 2,
}


def _deduplicate(findings: List[ReviewFinding]) -> List[ReviewFinding]:
    """Remove duplicate findings by overlapping line ranges and similar titles."""
    if not findings:
        return []

    unique: List[ReviewFinding] = []
    seen_keys: set = set()

    # Sort by severity (critical first) then line number
    severity_order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}
    sorted_findings = sorted(findings, key=lambda f: (severity_order.get(f.severity, 4), f.line_start))

    for f in sorted_findings:
        # Key: title similarity + overlapping lines
        key = (f.title.lower().strip(), f.line_start)
        if key not in seen_keys:
            # Also check for overlapping titles on nearby lines
            is_dup = False
            for existing in unique:
                if (existing.title.lower() == f.title.lower() and
                        abs(existing.line_start - f.line_start) <= 2):
                    is_dup = True
                    break
            if not is_dup:
                seen_keys.add(key)
                unique.append(f)

    return unique


def _calculate_health_score(findings: List[ReviewFinding]) -> int:
    """Calculate code health score (0-100) based on findings."""
    score = 100
    for f in findings:
        deduction = SEVERITY_WEIGHT.get(f.severity, 2)
        score -= deduction
    return max(0, min(100, score))


def _generate_summary(findings: List[ReviewFinding], language: str, health: int) -> str:
    """Generate a human-readable summary of the review."""
    if not findings:
        return f"✅ No issues found! This {language} code looks clean and well-written."

    counts = {}
    for f in findings:
        counts[f.category.value] = counts.get(f.category.value, 0) + 1

    severity_counts = {}
    for f in findings:
        severity_counts[f.severity.value] = severity_counts.get(f.severity.value, 0) + 1

    parts = [f"Found {len(findings)} issue{'s' if len(findings) != 1 else ''} in this {language} code."]

    if severity_counts.get("CRITICAL", 0):
        parts.append(f"⚠️ {severity_counts['CRITICAL']} critical issue{'s' if severity_counts['CRITICAL'] != 1 else ''} require immediate attention.")

    cat_parts = []
    for cat in ["BUG", "SECURITY", "PERFORMANCE", "STYLE", "SUGGESTION"]:
        if counts.get(cat, 0):
            icons = {"BUG": "🐛", "SECURITY": "🔒", "PERFORMANCE": "⚡", "STYLE": "🎨", "SUGGESTION": "💡"}
            cat_parts.append(f"{icons.get(cat, '')} {counts[cat]} {cat.lower()}")

    if cat_parts:
        parts.append("Breakdown: " + ", ".join(cat_parts) + ".")

    if health >= 80:
        parts.append(f"Overall health: {health}/100 — Good condition with minor improvements possible.")
    elif health >= 60:
        parts.append(f"Overall health: {health}/100 — Fair condition, several issues should be addressed.")
    elif health >= 40:
        parts.append(f"Overall health: {health}/100 — Needs attention, significant issues detected.")
    else:
        parts.append(f"Overall health: {health}/100 — Critical condition, major issues require immediate fixes.")

    return " ".join(parts)


def _build_stats(findings: List[ReviewFinding]) -> dict:
    """Build statistics dict for charts."""
    cat_counts = {}
    sev_counts = {}
    for f in findings:
        cat_counts[f.category.value] = cat_counts.get(f.category.value, 0) + 1
        sev_counts[f.severity.value] = sev_counts.get(f.severity.value, 0) + 1

    return {
        "by_category": cat_counts,
        "by_severity": sev_counts,
        "total": len(findings),
        "critical_count": sev_counts.get("CRITICAL", 0),
        "high_count": sev_counts.get("HIGH", 0),
    }


def generate(
    code: str,
    language: SupportedLanguage,
    source_type: SourceType,
    ast_findings: List[ReviewFinding],
    llm_findings: List[ReviewFinding],
    filename: str | None = None,
    diff_patch: str | None = None,
) -> ReviewResult:
    """Merge findings and generate the final review report.

    Args:
        code: Original source code.
        language: Detected language.
        source_type: Input method (code_paste, file_upload, github_pr).
        ast_findings: Findings from static AST analysis.
        llm_findings: Findings from LLM review.
        filename: Optional filename.

    Returns:
        Complete ReviewResult ready for API response.
    """
    # Merge and deduplicate
    all_findings = ast_findings + llm_findings
    unique_findings = _deduplicate(all_findings)

    # Sort: critical first, then by line number
    severity_order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}
    unique_findings.sort(key=lambda f: (severity_order.get(f.severity, 4), f.line_start))

    # Calculate metrics
    health_score = _calculate_health_score(unique_findings)
    stats = _build_stats(unique_findings)
    summary = _generate_summary(unique_findings, language.value, health_score)

    # Syntax highlighting
    highlighted = []
    try:
        from app.services.syntax_highlighter import highlight_lines
        highlighted = highlight_lines(code, language)
    except Exception as e:
        logger.warning(f"Syntax highlighting failed: {e}")

    result = ReviewResult(
        source_type=source_type,
        language=language.value,
        filename=filename,
        code=code,
        highlighted_lines=highlighted,
        diff_patch=diff_patch,
        findings=unique_findings,
        health_score=health_score,
        summary=summary,
        stats=stats,
    )

    logger.info(f"Report generated: {len(unique_findings)} findings, health={health_score}")
    return result
