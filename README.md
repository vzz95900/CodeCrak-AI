# CodeCrak AI 🔍

**AI-powered Code Review & Bug Detection Agent**

CodeCrak AI analyzes your code using AST-aware static analysis (Tree-sitter) and LLM-powered deep review (Gemini/OpenAI/Groq) to identify bugs, security vulnerabilities, performance issues, and code smells — with concrete fix suggestions for each finding.

## Features

- **Multi-mode input**: Paste code, upload files, or provide a GitHub PR URL
- **AST-aware analysis**: Tree-sitter powered static analysis catches real patterns (bare excepts, eval(), hardcoded secrets, SQL injection, buffer overflows, etc.)
- **LLM deep review**: Structured prompts to Gemini/GPT/Groq for semantic code review with line-by-line annotations
- **5 finding categories**: BUG, SECURITY, PERFORMANCE, STYLE, SUGGESTION
- **Severity scoring**: CRITICAL / HIGH / MEDIUM / LOW with confidence scores
- **Auto-fix suggestions**: One-click copyable code fixes for each issue
- **Code health score**: 0-100 score with weighted severity deductions
- **Review dashboard**: Premium dark UI with split-pane code viewer, inline annotations, Chart.js charts
- **Language support**: Python, JavaScript, TypeScript, Java, C++
- **Review history**: SQLite-backed persistence with full history browsing

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python, FastAPI |
| Frontend | HTML/CSS/JS (no framework) |
| LLM | Gemini API (primary), Groq, OpenAI (fallbacks) |
| Code Parsing | Tree-sitter (AST), Pygments |
| GitHub | httpx REST API client |
| Database | SQLite via SQLAlchemy (async) |
| Charts | Chart.js |

## Quick Start

### 1. Clone & setup
```bash
cd d:\Pjts\CodeCrak
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate  # macOS/Linux
pip install -r requirements.txt
```

### 2. Configure environment
```bash
copy .env.example .env
# Edit .env with your API keys (at minimum, set GEMINI_API_KEY)
```

### 3. Run
```bash
uvicorn app.main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/review/code` | Review pasted code |
| POST | `/api/review/file` | Review uploaded file |
| POST | `/api/review/github` | Review a GitHub PR |
| GET | `/api/reviews` | List past reviews |
| GET | `/api/reviews/{id}` | Get review details |
| GET | `/health` | Health check |

## Architecture

```
Input → Language Detector → AST Analyzer → LLM Reviewer → Report Generator → UI
                                ↓                ↓
                          Tree-sitter      Gemini/GPT/Groq
                         (deterministic)    (semantic AI)
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GEMINI_API_KEY` | Yes* | — | Google Gemini API key |
| `OPENAI_API_KEY` | No | — | OpenAI fallback |
| `GROQ_API_KEY` | No | — | Groq fallback |
| `GITHUB_TOKEN` | No | — | GitHub PAT for PR review |
| `LLM_PROVIDER` | No | `gemini` | Primary LLM provider |
| `LLM_MODEL` | No | `gemini-2.5-flash` | Model name |

*At least one LLM API key is required.

## License

MIT
