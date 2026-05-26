"""Language detection from file extensions, content heuristics, and Pygments."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional, Tuple

from pygments.lexers import guess_lexer, guess_lexer_for_filename
from pygments.util import ClassNotFound

from app.models.schemas import SupportedLanguage

logger = logging.getLogger(__name__)

# ── Extension → Language Map ────────────────────────────────────

EXTENSION_MAP: dict[str, SupportedLanguage] = {
    ".py": SupportedLanguage.PYTHON,
    ".pyw": SupportedLanguage.PYTHON,
    ".js": SupportedLanguage.JAVASCRIPT,
    ".mjs": SupportedLanguage.JAVASCRIPT,
    ".cjs": SupportedLanguage.JAVASCRIPT,
    ".jsx": SupportedLanguage.JAVASCRIPT,
    ".ts": SupportedLanguage.TYPESCRIPT,
    ".tsx": SupportedLanguage.TYPESCRIPT,
    ".java": SupportedLanguage.JAVA,
    ".cpp": SupportedLanguage.CPP,
    ".cxx": SupportedLanguage.CPP,
    ".cc": SupportedLanguage.CPP,
    ".c": SupportedLanguage.CPP,
    ".h": SupportedLanguage.CPP,
    ".hpp": SupportedLanguage.CPP,
}

# ── Content Heuristic Patterns ──────────────────────────────────

CONTENT_PATTERNS: list[Tuple[re.Pattern, SupportedLanguage]] = [
    (re.compile(r"^\s*(import\s+\w+|from\s+\w+\s+import|def\s+\w+|class\s+\w+.*:)", re.MULTILINE), SupportedLanguage.PYTHON),
    (re.compile(r"(function\s+\w+|const\s+\w+\s*=|let\s+\w+\s*=|=>\s*\{|require\(|module\.exports)", re.MULTILINE), SupportedLanguage.JAVASCRIPT),
    (re.compile(r"(interface\s+\w+|type\s+\w+\s*=|:\s*(string|number|boolean|void)\b)", re.MULTILINE), SupportedLanguage.TYPESCRIPT),
    (re.compile(r"(public\s+class\s+\w+|private\s+\w+\s+\w+\(|System\.out\.print)", re.MULTILINE), SupportedLanguage.JAVA),
    (re.compile(r"(#include\s*<|std::|iostream|int\s+main\s*\(|cout\s*<<|nullptr)", re.MULTILINE), SupportedLanguage.CPP),
]

# ── Pygments Language Name → Our Enum ───────────────────────────

PYGMENTS_MAP: dict[str, SupportedLanguage] = {
    "python": SupportedLanguage.PYTHON,
    "python3": SupportedLanguage.PYTHON,
    "javascript": SupportedLanguage.JAVASCRIPT,
    "typescript": SupportedLanguage.TYPESCRIPT,
    "java": SupportedLanguage.JAVA,
    "c": SupportedLanguage.CPP,
    "c++": SupportedLanguage.CPP,
    "cpp": SupportedLanguage.CPP,
}


def detect_language(
    code: str,
    filename: Optional[str] = None,
    language_hint: Optional[str] = None,
) -> SupportedLanguage:
    """Detect the programming language of the given code.

    Priority: explicit hint → filename extension → content heuristics → Pygments.
    """
    # 1. Explicit hint
    if language_hint:
        hint_lower = language_hint.lower().strip()
        for lang in SupportedLanguage:
            if lang.value == hint_lower:
                return lang
        # Check common aliases
        alias_map = {
            "py": SupportedLanguage.PYTHON,
            "js": SupportedLanguage.JAVASCRIPT,
            "ts": SupportedLanguage.TYPESCRIPT,
            "c++": SupportedLanguage.CPP,
            "c": SupportedLanguage.CPP,
        }
        if hint_lower in alias_map:
            return alias_map[hint_lower]

    # 2. Filename extension
    if filename:
        ext = Path(filename).suffix.lower()
        if ext in EXTENSION_MAP:
            logger.info(f"Language detected from extension '{ext}': {EXTENSION_MAP[ext].value}")
            return EXTENSION_MAP[ext]

    # 3. Content heuristics
    for pattern, lang in CONTENT_PATTERNS:
        if pattern.search(code):
            logger.info(f"Language detected from content heuristics: {lang.value}")
            return lang

    # 4. Pygments fallback
    try:
        if filename:
            lexer = guess_lexer_for_filename(filename, code)
        else:
            lexer = guess_lexer(code)
        lexer_name = lexer.name.lower()
        for key, lang in PYGMENTS_MAP.items():
            if key in lexer_name:
                logger.info(f"Language detected via Pygments ({lexer.name}): {lang.value}")
                return lang
    except ClassNotFound:
        pass

    logger.warning("Could not detect language, defaulting to UNKNOWN")
    return SupportedLanguage.UNKNOWN


def get_pygments_language_name(lang: SupportedLanguage) -> str:
    """Get the Pygments lexer name for syntax highlighting."""
    return {
        SupportedLanguage.PYTHON: "python",
        SupportedLanguage.JAVASCRIPT: "javascript",
        SupportedLanguage.TYPESCRIPT: "typescript",
        SupportedLanguage.JAVA: "java",
        SupportedLanguage.CPP: "cpp",
        SupportedLanguage.UNKNOWN: "text",
    }.get(lang, "text")
