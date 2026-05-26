"""AST-aware static analysis using Tree-sitter for real pattern detection."""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from app.models.schemas import FindingCategory, ReviewFinding, Severity, SupportedLanguage

logger = logging.getLogger(__name__)


# ── Tree-sitter lazy loader ─────────────────────────────────────

_parsers: dict[str, object] = {}


def _get_parser(lang: SupportedLanguage):
    """Lazily create and cache a tree-sitter Parser for the given language."""
    if lang in _parsers:
        return _parsers[lang]

    try:
        from tree_sitter import Language, Parser

        lang_mod = None
        if lang == SupportedLanguage.PYTHON:
            import tree_sitter_python as lang_mod
        elif lang == SupportedLanguage.JAVASCRIPT:
            import tree_sitter_javascript as lang_mod
        elif lang == SupportedLanguage.TYPESCRIPT:
            import tree_sitter_typescript as lang_mod
        elif lang == SupportedLanguage.JAVA:
            import tree_sitter_java as lang_mod
        elif lang == SupportedLanguage.CPP:
            import tree_sitter_cpp as lang_mod

        if lang_mod is None:
            _parsers[lang] = None
            return None

        # typescript module exposes language_typescript() instead of language()
        if lang == SupportedLanguage.TYPESCRIPT:
            ts_language = Language(lang_mod.language_typescript())
        else:
            ts_language = Language(lang_mod.language())

        parser = Parser(ts_language)
        _parsers[lang] = (parser, ts_language)
        return parser, ts_language

    except Exception as e:
        logger.warning(f"Tree-sitter unavailable for {lang.value}: {e}")
        _parsers[lang] = None
        return None


# ── Tree Walking Helpers ────────────────────────────────────────

def _walk_tree(node, callback, code_bytes: bytes):
    """Recursively walk the AST and call callback(node, code_bytes) on each node."""
    callback(node, code_bytes)
    for child in node.children:
        _walk_tree(child, callback, code_bytes)


def _collect_nodes_by_type(root, node_type: str) -> list:
    """Collect all descendant nodes matching a given type."""
    results = []

    def _visit(node, _):
        if node.type == node_type:
            results.append(node)

    _walk_tree(root, _visit, b"")
    return results


def _collect_nodes_by_types(root, node_types: set) -> list:
    """Collect all descendant nodes matching any of the given types."""
    results = []

    def _visit(node, _):
        if node.type in node_types:
            results.append(node)

    _walk_tree(root, _visit, b"")
    return results


def _node_text(node, code_bytes: bytes) -> str:
    """Extract the source text for a node."""
    return code_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _find_child_by_type(node, child_type: str):
    """Find the first direct child of a given type."""
    for child in node.children:
        if child.type == child_type:
            return child
    return None


def _find_child_by_field(node, field_name: str):
    """Find a child by field name."""
    return node.child_by_field_name(field_name)


# ── Regex-based fallback patterns (always available) ────────────

SECRET_PATTERNS = [
    re.compile(r"""(?:password|passwd|pwd|secret|api_key|apikey|token|auth)\s*=\s*['"][^'"]{4,}['"]""", re.IGNORECASE),
    re.compile(r"""(?:AWS|aws)[_]?(?:SECRET|ACCESS)[_]?(?:KEY|ID)\s*=\s*['"][^'"]+['"]""", re.IGNORECASE),
]

SQL_INJECTION_PATTERN = re.compile(
    r"""\.execute\s*\(\s*f['"]|\.execute\s*\(\s*['"].*%s|\.execute\s*\(\s*['"].*\+\s*""",
    re.IGNORECASE,
)


def _regex_findings(code: str, lang: SupportedLanguage) -> List[ReviewFinding]:
    """Regex-based checks that work for any language."""
    findings: List[ReviewFinding] = []
    lines = code.split("\n")

    for i, line in enumerate(lines, 1):
        # Hardcoded secrets
        for pat in SECRET_PATTERNS:
            if pat.search(line):
                findings.append(ReviewFinding(
                    category=FindingCategory.SECURITY,
                    severity=Severity.CRITICAL,
                    confidence=0.85,
                    line_start=i, line_end=i,
                    title="Hardcoded Secret Detected",
                    message="Potential hardcoded credential found. Never commit secrets to source code — use environment variables or a secret manager.",
                    suggested_fix="# Use environment variables instead:\nimport os\nvalue = os.environ.get('SECRET_NAME')",
                    source="ast",
                ))
                break

        # SQL injection
        if SQL_INJECTION_PATTERN.search(line):
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY,
                severity=Severity.CRITICAL,
                confidence=0.80,
                line_start=i, line_end=i,
                title="Potential SQL Injection",
                message="String interpolation in SQL query. Use parameterized queries to prevent SQL injection attacks.",
                suggested_fix="cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))",
                source="ast",
            ))

    return findings


# ── Python-specific AST checks ──────────────────────────────────

def _python_ast_checks(code: str, parser_pair) -> List[ReviewFinding]:
    findings: List[ReviewFinding] = []
    if parser_pair is None:
        return _python_regex_fallback(code)

    parser, ts_lang = parser_pair
    code_bytes = code.encode("utf-8")
    tree = parser.parse(code_bytes)
    root = tree.root_node

    # 1. Bare except blocks
    except_nodes = _collect_nodes_by_type(root, "except_clause")
    for node in except_nodes:
        text = _node_text(node, code_bytes)
        # A bare except has no exception type — just "except:" with no parens
        first_line = text.split(":")[0].strip()
        if first_line == "except":
            findings.append(ReviewFinding(
                category=FindingCategory.BUG,
                severity=Severity.HIGH,
                confidence=0.90,
                line_start=node.start_point[0] + 1,
                line_end=node.end_point[0] + 1,
                title="Bare except Block",
                message="Bare 'except:' catches all exceptions including SystemExit and KeyboardInterrupt. Catch specific exceptions instead.",
                suggested_fix="except Exception as e:\n    logger.error(f'Error: {e}')\n    raise",
                source="ast",
            ))

    # 2. Mutable default arguments
    func_nodes = _collect_nodes_by_type(root, "function_definition")
    for func_node in func_nodes:
        params_node = _find_child_by_field(func_node, "parameters")
        if params_node:
            # Look for default_parameter children with list or dict defaults
            for param in params_node.children:
                if param.type == "default_parameter":
                    value_node = _find_child_by_field(param, "value")
                    if value_node and value_node.type in ("list", "dictionary"):
                        findings.append(ReviewFinding(
                            category=FindingCategory.BUG,
                            severity=Severity.HIGH,
                            confidence=0.95,
                            line_start=param.start_point[0] + 1,
                            line_end=param.end_point[0] + 1,
                            title="Mutable Default Argument",
                            message="Using a mutable default argument (list or dict) is a common Python pitfall. The default is shared across all calls.",
                            suggested_fix="def func(items=None):\n    if items is None:\n        items = []",
                            source="ast",
                        ))

    # 3. eval() usage
    call_nodes = _collect_nodes_by_type(root, "call")
    for call_node in call_nodes:
        func = _find_child_by_field(call_node, "function")
        if func and func.type == "identifier" and _node_text(func, code_bytes) == "eval":
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY,
                severity=Severity.CRITICAL,
                confidence=0.95,
                line_start=call_node.start_point[0] + 1,
                line_end=call_node.end_point[0] + 1,
                title="Use of eval()",
                message="eval() executes arbitrary code and is a major security risk. Use ast.literal_eval() for safe parsing or refactor to avoid dynamic evaluation.",
                suggested_fix="import ast\nresult = ast.literal_eval(expression)",
                source="ast",
            ))

    # 4. Empty function bodies (just pass or ...)
    for func_node in func_nodes:
        body_node = _find_child_by_field(func_node, "body")
        if body_node and body_node.type == "block":
            # Get non-comment statements
            stmts = [c for c in body_node.named_children if c.type != "comment"]
            if len(stmts) == 1:
                stmt = stmts[0]
                stmt_text = _node_text(stmt, code_bytes).strip()
                if stmt_text in ("pass", "..."):
                    findings.append(ReviewFinding(
                        category=FindingCategory.SUGGESTION,
                        severity=Severity.LOW,
                        confidence=0.70,
                        line_start=stmt.start_point[0] + 1,
                        line_end=stmt.end_point[0] + 1,
                        title="Empty Function Body",
                        message="Function body contains only 'pass' or '...'. If intentional (abstract method), add a docstring. Otherwise, implement the function.",
                        suggested_fix=None,
                        source="ast",
                    ))

    # 5. Unreachable code after return
    for func_node in func_nodes:
        body_node = _find_child_by_field(func_node, "body")
        if body_node and body_node.type == "block":
            stmts = [c for c in body_node.named_children if c.type != "comment"]
            for idx, stmt in enumerate(stmts):
                if stmt.type == "return_statement" and idx < len(stmts) - 1:
                    next_stmt = stmts[idx + 1]
                    findings.append(ReviewFinding(
                        category=FindingCategory.BUG,
                        severity=Severity.MEDIUM,
                        confidence=0.90,
                        line_start=next_stmt.start_point[0] + 1,
                        line_end=next_stmt.end_point[0] + 1,
                        title="Unreachable Code",
                        message="Code after a return statement is unreachable and will never execute.",
                        suggested_fix=None,
                        source="ast",
                    ))
                    break

    # 6. exec() usage
    for call_node in call_nodes:
        func = _find_child_by_field(call_node, "function")
        if func and func.type == "identifier" and _node_text(func, code_bytes) == "exec":
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY,
                severity=Severity.CRITICAL,
                confidence=0.90,
                line_start=call_node.start_point[0] + 1,
                line_end=call_node.end_point[0] + 1,
                title="Use of exec()",
                message="exec() executes arbitrary code strings and is a serious security risk.",
                suggested_fix="# Refactor to avoid exec(). Use dispatch tables or importlib.",
                source="ast",
            ))

    return findings


def _python_regex_fallback(code: str) -> List[ReviewFinding]:
    """Fallback Python checks when tree-sitter is not available."""
    findings: List[ReviewFinding] = []
    lines = code.split("\n")
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("except:") or stripped == "except :":
            findings.append(ReviewFinding(
                category=FindingCategory.BUG, severity=Severity.HIGH, confidence=0.85,
                line_start=i, line_end=i, title="Bare except Block",
                message="Bare 'except:' catches all exceptions. Catch specific exceptions instead.",
                suggested_fix="except Exception as e:", source="ast",
            ))
        if "eval(" in stripped and not stripped.startswith("#"):
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY, severity=Severity.CRITICAL, confidence=0.80,
                line_start=i, line_end=i, title="Use of eval()",
                message="eval() executes arbitrary code. Use ast.literal_eval() instead.",
                suggested_fix="import ast\nresult = ast.literal_eval(expression)", source="ast",
            ))
    return findings


# ── JavaScript / TypeScript checks ──────────────────────────────

def _js_ts_ast_checks(code: str, parser_pair, lang: SupportedLanguage) -> List[ReviewFinding]:
    findings: List[ReviewFinding] = []
    lines = code.split("\n")
    code_bytes = code.encode("utf-8")

    if parser_pair:
        parser, ts_lang = parser_pair
        tree = parser.parse(code_bytes)
        root = tree.root_node

        # 1. eval() usage via tree walking
        call_nodes = _collect_nodes_by_type(root, "call_expression")
        for call_node in call_nodes:
            func = _find_child_by_field(call_node, "function")
            if func and func.type == "identifier" and _node_text(func, code_bytes) == "eval":
                findings.append(ReviewFinding(
                    category=FindingCategory.SECURITY, severity=Severity.CRITICAL, confidence=0.95,
                    line_start=call_node.start_point[0] + 1, line_end=call_node.end_point[0] + 1,
                    title="Use of eval()", message="eval() executes arbitrary code and is a critical security risk.",
                    suggested_fix="// Use JSON.parse() for data or refactor logic", source="ast",
                ))

        # 2. var declarations
        var_nodes = _collect_nodes_by_type(root, "variable_declaration")
        for var_node in var_nodes:
            text = _node_text(var_node, code_bytes)
            if text.strip().startswith("var "):
                findings.append(ReviewFinding(
                    category=FindingCategory.STYLE, severity=Severity.LOW, confidence=0.95,
                    line_start=var_node.start_point[0] + 1, line_end=var_node.end_point[0] + 1,
                    title="Use of 'var'", message="'var' has function scope which can cause bugs. Use 'let' or 'const' instead.",
                    suggested_fix=text.replace("var ", "const ", 1), source="ast",
                ))

    # Regex fallbacks for JS/TS
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if "innerHTML" in stripped and "=" in stripped:
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY, severity=Severity.HIGH, confidence=0.80,
                line_start=i, line_end=i, title="DOM XSS Risk: innerHTML",
                message="Setting innerHTML with user input can lead to XSS attacks. Use textContent or sanitize input.",
                suggested_fix="element.textContent = userInput; // Safe alternative", source="ast",
            ))
        if re.match(r"\s*console\.(log|debug|warn|error)\(", stripped):
            findings.append(ReviewFinding(
                category=FindingCategory.STYLE, severity=Severity.LOW, confidence=0.70,
                line_start=i, line_end=i, title="Console Statement Left in Code",
                message="Remove console statements before production deployment.",
                suggested_fix=None, source="ast",
            ))
        if "==" in stripped and "===" not in stripped and not stripped.startswith("//"):
            if not re.search(r"""['"].*==.*['"]""", stripped):
                findings.append(ReviewFinding(
                    category=FindingCategory.BUG, severity=Severity.MEDIUM, confidence=0.75,
                    line_start=i, line_end=i, title="Loose Equality (==)",
                    message="Use strict equality (===) to avoid type coercion bugs.",
                    suggested_fix=None, source="ast",
                ))

    return findings


# ── Java checks ─────────────────────────────────────────────────

def _java_ast_checks(code: str, parser_pair) -> List[ReviewFinding]:
    findings: List[ReviewFinding] = []
    lines = code.split("\n")

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if re.match(r"}\s*catch\s*\([^)]+\)\s*\{\s*\}", stripped):
            findings.append(ReviewFinding(
                category=FindingCategory.BUG, severity=Severity.HIGH, confidence=0.90,
                line_start=i, line_end=i, title="Empty Catch Block",
                message="Empty catch block silently swallows exceptions. Log the error or handle it properly.",
                suggested_fix="} catch (Exception e) {\n    logger.error(\"Error occurred\", e);\n    throw e;\n}",
                source="ast",
            ))
        if re.search(r'(password|secret|key)\s*=\s*"[^"]+"', stripped, re.IGNORECASE):
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY, severity=Severity.CRITICAL, confidence=0.85,
                line_start=i, line_end=i, title="Hardcoded Credential",
                message="Hardcoded credential detected. Use environment variables or a secure vault.",
                suggested_fix='String password = System.getenv("DB_PASSWORD");', source="ast",
            ))
        if re.match(r"\s*public\s+\w+\s+\w+\s*;", stripped):
            if not any(kw in stripped for kw in ["class ", "interface ", "void ", "static ", "final "]):
                findings.append(ReviewFinding(
                    category=FindingCategory.STYLE, severity=Severity.MEDIUM, confidence=0.75,
                    line_start=i, line_end=i, title="Public Field",
                    message="Public fields break encapsulation. Use private fields with getters/setters.",
                    suggested_fix=stripped.replace("public", "private"), source="ast",
                ))

    return findings


# ── C++ checks ──────────────────────────────────────────────────

def _cpp_ast_checks(code: str, parser_pair) -> List[ReviewFinding]:
    findings: List[ReviewFinding] = []
    lines = code.split("\n")

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if re.search(r"\bnew\s+\w+", stripped) and "unique_ptr" not in stripped and "shared_ptr" not in stripped:
            findings.append(ReviewFinding(
                category=FindingCategory.SUGGESTION, severity=Severity.MEDIUM, confidence=0.70,
                line_start=i, line_end=i, title="Raw new Without Smart Pointer",
                message="Prefer std::unique_ptr or std::shared_ptr over raw 'new' to prevent memory leaks.",
                suggested_fix="auto ptr = std::make_unique<Type>(args);", source="ast",
            ))
        if re.search(r"\bsprintf\s*\(", stripped):
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY, severity=Severity.HIGH, confidence=0.90,
                line_start=i, line_end=i, title="Use of sprintf (Buffer Overflow Risk)",
                message="sprintf does not check buffer bounds. Use snprintf or std::format instead.",
                suggested_fix="snprintf(buffer, sizeof(buffer), format, args);", source="ast",
            ))
        if re.search(r"\bgets\s*\(", stripped):
            findings.append(ReviewFinding(
                category=FindingCategory.SECURITY, severity=Severity.CRITICAL, confidence=0.95,
                line_start=i, line_end=i, title="Use of gets() (Removed in C11)",
                message="gets() is inherently unsafe and was removed in C11. Use fgets() instead.",
                suggested_fix="fgets(buffer, sizeof(buffer), stdin);", source="ast",
            ))

    return findings


# ── Main Entry Point ────────────────────────────────────────────

def analyze(code: str, language: SupportedLanguage) -> List[ReviewFinding]:
    """Run AST-aware static analysis on the given code.

    Returns a list of findings from deterministic pattern matching.
    """
    logger.info(f"Running AST analysis for {language.value} ({len(code)} chars)")

    # Always run cross-language regex checks
    findings = _regex_findings(code, language)

    # Get tree-sitter parser
    parser_pair = _get_parser(language) if language != SupportedLanguage.UNKNOWN else None

    # Language-specific checks
    if language == SupportedLanguage.PYTHON:
        findings.extend(_python_ast_checks(code, parser_pair))
    elif language in (SupportedLanguage.JAVASCRIPT, SupportedLanguage.TYPESCRIPT):
        findings.extend(_js_ts_ast_checks(code, parser_pair, language))
    elif language == SupportedLanguage.JAVA:
        findings.extend(_java_ast_checks(code, parser_pair))
    elif language == SupportedLanguage.CPP:
        findings.extend(_cpp_ast_checks(code, parser_pair))

    # Deduplicate by (line_start, title)
    seen = set()
    unique = []
    for f in findings:
        key = (f.line_start, f.title)
        if key not in seen:
            seen.add(key)
            unique.append(f)

    logger.info(f"AST analysis found {len(unique)} issues")
    return unique
