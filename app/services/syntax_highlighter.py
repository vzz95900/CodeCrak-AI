"""Syntax highlighting using Pygments — returns HTML with CSS classes."""

from __future__ import annotations

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, TextLexer
from pygments.util import ClassNotFound

from app.models.schemas import SupportedLanguage

# Dark theme matching our UI
_formatter = HtmlFormatter(
    style="monokai",
    nowrap=False,
    cssclass="highlight",
    linenos=False,       # We handle line numbers ourselves
    wrapcode=True,
)

LEXER_MAP = {
    SupportedLanguage.PYTHON: "python",
    SupportedLanguage.JAVASCRIPT: "javascript",
    SupportedLanguage.TYPESCRIPT: "typescript",
    SupportedLanguage.JAVA: "java",
    SupportedLanguage.CPP: "cpp",
}


def highlight_code(code: str, language: SupportedLanguage) -> str:
    """Return syntax-highlighted HTML for the given code."""
    lexer_name = LEXER_MAP.get(language)
    try:
        lexer = get_lexer_by_name(lexer_name) if lexer_name else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    return highlight(code, lexer, _formatter)


def get_highlight_css() -> str:
    """Return the CSS needed for Pygments highlighting, themed for dark UI."""
    base_css = _formatter.get_style_defs(".highlight")
    # Override backgrounds to be transparent (our UI handles bg)
    overrides = """
.highlight { background: transparent !important; }
.highlight pre { background: transparent !important; margin: 0; padding: 0; }
.highlight code { background: transparent !important; }
"""
    return base_css + overrides


def highlight_lines(code: str, language: SupportedLanguage) -> list[str]:
    """Return a list of HTML strings, one per line, with syntax highlighting.
    
    This is used for per-line rendering in the split-pane view.
    """
    lexer_name = LEXER_MAP.get(language)
    try:
        lexer = get_lexer_by_name(lexer_name) if lexer_name else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()

    # Highlight full code, then split into lines
    per_line_formatter = HtmlFormatter(
        style="monokai",
        nowrap=True,
    )
    full_html = highlight(code, lexer, per_line_formatter)
    # Split on newlines, preserving HTML spans across lines
    lines = full_html.split("\n")
    # Remove trailing empty line from split
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return lines
