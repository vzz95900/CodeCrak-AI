"""GitHub PR integration — fetches diffs and file contents via REST API."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import List, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class PRFile:
    """A single file changed in a Pull Request."""
    filename: str
    status: str  # added, modified, removed, renamed
    patch: Optional[str] = None
    content: Optional[str] = None
    additions: int = 0
    deletions: int = 0


@dataclass
class PRInfo:
    """Pull Request metadata and changed files."""
    title: str
    description: str
    base_branch: str
    head_branch: str
    owner: str
    repo: str
    pr_number: int
    files: List[PRFile]
    total_additions: int = 0
    total_deletions: int = 0


def parse_pr_url(url: str) -> tuple[str, str, int]:
    """Extract owner, repo, and PR number from a GitHub PR URL.

    Supports formats:
      https://github.com/owner/repo/pull/123
      github.com/owner/repo/pull/123
    """
    pattern = r"(?:https?://)?github\.com/([^/]+)/([^/]+)/pull/(\d+)"
    match = re.match(pattern, url.strip())
    if not match:
        raise ValueError(
            f"Invalid GitHub PR URL: {url}. "
            f"Expected format: https://github.com/owner/repo/pull/123"
        )
    return match.group(1), match.group(2), int(match.group(3))


async def fetch_pr(pr_url: str) -> PRInfo:
    """Fetch PR metadata and changed files from GitHub API.

    Args:
        pr_url: Full GitHub PR URL.

    Returns:
        PRInfo with all changed files and their content.

    Raises:
        ValueError: If URL is invalid.
        httpx.HTTPStatusError: If GitHub API returns an error.
    """
    owner, repo, pr_number = parse_pr_url(pr_url)
    logger.info(f"Fetching PR #{pr_number} from {owner}/{repo}")

    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "CodeCrak-AI/1.0",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"

    async with httpx.AsyncClient(timeout=30.0) as client:
        # Fetch PR metadata
        pr_resp = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}",
            headers=headers,
        )
        pr_resp.raise_for_status()
        pr_data = pr_resp.json()

        # Fetch changed files (paginated — up to 100)
        files_resp = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}/files",
            headers=headers,
            params={"per_page": 100},
        )
        files_resp.raise_for_status()
        files_data = files_resp.json()

        # Build file list and fetch raw content for non-deleted files
        pr_files: List[PRFile] = []
        total_add = 0
        total_del = 0

        for f in files_data:
            status = f.get("status", "modified")
            pr_file = PRFile(
                filename=f["filename"],
                status=status,
                patch=f.get("patch"),
                additions=f.get("additions", 0),
                deletions=f.get("deletions", 0),
            )
            total_add += pr_file.additions
            total_del += pr_file.deletions

            # Fetch raw file content for non-deleted files
            if status != "removed" and f.get("raw_url"):
                try:
                    raw_resp = await client.get(f["raw_url"], headers=headers)
                    raw_resp.raise_for_status()
                    pr_file.content = raw_resp.text
                except Exception as e:
                    logger.warning(f"Could not fetch content for {f['filename']}: {e}")

            pr_files.append(pr_file)

    pr_info = PRInfo(
        title=pr_data.get("title", ""),
        description=pr_data.get("body", "") or "",
        base_branch=pr_data.get("base", {}).get("ref", "main"),
        head_branch=pr_data.get("head", {}).get("ref", ""),
        owner=owner,
        repo=repo,
        pr_number=pr_number,
        files=pr_files,
        total_additions=total_add,
        total_deletions=total_del,
    )

    logger.info(f"Fetched {len(pr_files)} files (+{total_add}/-{total_del})")
    return pr_info
