"""LLM-powered deep code review with well-engineered prompts."""

from __future__ import annotations

import json
import logging
import re
from typing import List, Optional

from app.core.config import settings
from app.models.schemas import (
    FindingCategory,
    ReviewFinding,
    Severity,
    SupportedLanguage,
)

logger = logging.getLogger(__name__)

# ── System Prompt ───────────────────────────────────────────────

SYSTEM_PROMPT = """You are an elite senior code reviewer with deep expertise in software security, performance optimization, and clean code practices. You specialize in {language} development.

Your task is to review the provided source code and identify issues across these categories:
- **BUG**: Logic errors, off-by-one errors, null reference risks, race conditions, incorrect API usage
- **SECURITY**: Injection vulnerabilities, authentication flaws, data exposure, insecure defaults
- **PERFORMANCE**: Unnecessary allocations, O(n²) algorithms, blocking calls, memory leaks, N+1 queries
- **STYLE**: Naming conventions, code organization, readability issues, dead code
- **SUGGESTION**: Better patterns, modern language features, refactoring opportunities

Rules:
1. Be precise — reference exact line numbers
2. Only report REAL issues with high confidence, not stylistic nitpicks unless they impact maintainability
3. For each issue, provide a concrete code fix
4. Severity must reflect actual impact: CRITICAL = exploitable/crash, HIGH = likely bug/vuln, MEDIUM = code smell, LOW = suggestion
5. Do NOT duplicate issues already found by static analysis (listed in EXISTING_FINDINGS)
6. Return ONLY valid JSON — no markdown, no commentary outside the JSON"""

# ── User Prompt Template ────────────────────────────────────────

USER_PROMPT = """Review this {language} code and find bugs, security issues, performance problems, and improvements.

## SOURCE CODE (with line numbers):
```
{numbered_code}
```

## EXISTING FINDINGS (from static analysis — do NOT duplicate these):
{existing_findings}

## RESPONSE FORMAT:
Return a JSON array of findings. Each finding must be an object with these exact keys:
```json
[
  {{
    "category": "BUG|SECURITY|PERFORMANCE|STYLE|SUGGESTION",
    "severity": "CRITICAL|HIGH|MEDIUM|LOW",
    "confidence": 0.85,
    "line_start": 10,
    "line_end": 12,
    "title": "Short descriptive title",
    "message": "Detailed explanation of the issue and why it matters",
    "suggested_fix": "The corrected code snippet"
  }}
]
```

Return an empty array `[]` if no issues are found. Return ONLY the JSON array, nothing else."""


def _add_line_numbers(code: str) -> str:
    """Add line numbers to code for precise LLM references."""
    lines = code.split("\n")
    width = len(str(len(lines)))
    return "\n".join(f"{i:>{width}} | {line}" for i, line in enumerate(lines, 1))


def _format_existing_findings(findings: List[ReviewFinding]) -> str:
    """Format existing AST findings as context for the LLM."""
    if not findings:
        return "None found yet."
    parts = []
    for f in findings:
        parts.append(f"- Line {f.line_start}: [{f.category.value}] {f.title}")
    return "\n".join(parts)


# ── LLM Client Calls ───────────────────────────────────────────

async def _call_gemini(system: str, user: str) -> str:
    """Call Google Gemini API."""
    from google import genai

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=settings.llm_model,
        contents=user,
        config={
            "system_instruction": system,
            "temperature": settings.llm_temperature,
            "max_output_tokens": settings.llm_max_tokens,
        },
    )
    return response.text


async def _call_openai(system: str, user: str) -> str:
    """Call OpenAI API."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    return response.choices[0].message.content


async def _call_groq(system: str, user: str) -> str:
    """Call Groq API."""
    from groq import AsyncGroq

    client = AsyncGroq(api_key=settings.groq_api_key)
    response = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    return response.choices[0].message.content


# ── Provider Router with Fallback ───────────────────────────────

PROVIDERS = {
    "gemini": _call_gemini,
    "openai": _call_openai,
    "groq": _call_groq,
}

FALLBACK_ORDER = {
    "gemini": ["groq", "openai"],
    "openai": ["groq", "gemini"],
    "groq": ["gemini", "openai"],
}


async def _call_llm(system: str, user: str) -> str:
    """Call the configured LLM with automatic fallback."""
    primary = settings.llm_provider
    providers_to_try = [primary] + FALLBACK_ORDER.get(primary, [])

    for provider in providers_to_try:
        call_fn = PROVIDERS.get(provider)
        if call_fn is None:
            continue

        # Check if API key is configured (reject empty and placeholder values)
        key_attr = f"{provider}_api_key" if provider != "gemini" else "gemini_api_key"
        key_val = getattr(settings, key_attr, "") or ""
        if not key_val or key_val.startswith("your-") or key_val.endswith("-here"):
            logger.debug(f"Skipping {provider} — no valid API key configured")
            continue

        try:
            logger.info(f"Calling LLM provider: {provider}")
            result = await call_fn(system, user)
            return result
        except Exception as e:
            logger.warning(f"LLM call to {provider} failed: {e}")
            continue

    raise RuntimeError("All LLM providers failed — no valid API key configured. Add your GEMINI_API_KEY to .env")


# ── Response Parser ─────────────────────────────────────────────

def _parse_llm_response(raw: str) -> List[ReviewFinding]:
    """Parse the LLM's JSON response into ReviewFinding objects."""
    # Strip markdown code fences if present
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    text = text.strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Try to extract JSON array from the response
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
            except json.JSONDecodeError:
                logger.error(f"Failed to parse LLM response as JSON")
                return []
        else:
            logger.error("No JSON array found in LLM response")
            return []

    if not isinstance(data, list):
        data = [data]

    findings: List[ReviewFinding] = []
    for item in data:
        try:
            findings.append(ReviewFinding(
                category=FindingCategory(item.get("category", "SUGGESTION")),
                severity=Severity(item.get("severity", "MEDIUM")),
                confidence=float(item.get("confidence", 0.7)),
                line_start=max(1, int(item.get("line_start", 1))),
                line_end=max(1, int(item.get("line_end", item.get("line_start", 1)))),
                title=str(item.get("title", "Issue Found")),
                message=str(item.get("message", "")),
                suggested_fix=item.get("suggested_fix"),
                source="llm",
            ))
        except (ValueError, KeyError) as e:
            logger.warning(f"Skipping malformed finding: {e}")
            continue

    return findings


# ── Main Entry Point ────────────────────────────────────────────

async def review(
    code: str,
    language: SupportedLanguage,
    ast_findings: List[ReviewFinding],
) -> List[ReviewFinding]:
    """Run LLM-powered code review and return additional findings.

    Args:
        code: Source code to review.
        language: Detected programming language.
        ast_findings: Findings already detected by AST analysis (to avoid duplication).

    Returns:
        List of new LLM-detected findings (not duplicating AST findings).
    """
    logger.info(f"Starting LLM review for {language.value}")

    lang_name = language.value.replace("cpp", "C++")
    system = SYSTEM_PROMPT.format(language=lang_name)
    user = USER_PROMPT.format(
        language=lang_name,
        numbered_code=_add_line_numbers(code),
        existing_findings=_format_existing_findings(ast_findings),
    )

    raw_response = await _call_llm(system, user)
    llm_findings = _parse_llm_response(raw_response)

    logger.info(f"LLM review found {len(llm_findings)} additional issues")
    return llm_findings
