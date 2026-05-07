"""Stub MCP tools for the PR Review workflow.

These functions are pure Python so they can be:
  * exposed via the MCP Gateway server (`mcp_gateway/server.py`), and
  * imported directly by the agent runtime as an in-process fallback when
    a live MCP gateway is not reachable.

`fetch_pr_metadata` accepts either:
  * a fixture id like ``"PR-101"`` (offline, deterministic), or
  * a real GitHub PR reference in any of these forms::

        owner/repo#123
        owner/repo/pull/123
        https://github.com/owner/repo/pull/123

In the GitHub case the tool calls the public REST API and (if set)
authenticates with the ``GITHUB_TOKEN`` environment variable - required
for private repos and to avoid the 60-req/hour anonymous rate limit.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

# ---------------------------------------------------------------------------
# Fixtures - simulate an upstream VCS / analysis service.
# ---------------------------------------------------------------------------
_PR_FIXTURES: dict[str, dict[str, Any]] = {
    "PR-101": {
        "id": "PR-101",
        "title": "Add user login endpoint",
        "author": "alice",
        "repo": "acme/widgets",
        "base": "main",
        "head": "feat/login",
        "files_changed": [
            {
                "path": "src/auth/login.py",
                "additions": 42,
                "deletions": 0,
                "diff": (
                    "+def login(user, password):\n"
                    "+    query = \"SELECT * FROM users WHERE name='\" + user + \"'\"\n"
                    "+    db.execute(query)\n"
                    "+    print('password=' + password)\n"
                    "+    return True\n"
                ),
            },
            {
                "path": "src/auth/__init__.py",
                "additions": 1,
                "deletions": 0,
                "diff": "+from .login import login\n",
            },
        ],
    },
    "PR-202": {
        "id": "PR-202",
        "title": "Refactor pricing helper",
        "author": "bob",
        "repo": "acme/widgets",
        "base": "main",
        "head": "chore/pricing",
        "files_changed": [
            {
                "path": "src/pricing.py",
                "additions": 8,
                "deletions": 6,
                "diff": (
                    "-def total(items):\n"
                    "-    return sum(i.price for i in items)\n"
                    "+def total(items: list) -> float:\n"
                    "+    \"\"\"Return the sum of item prices.\"\"\"\n"
                    "+    return sum(i.price for i in items)\n"
                ),
            }
        ],
    },
}


# ---------------------------------------------------------------------------
# Tool 1: fetch_pr_metadata
# ---------------------------------------------------------------------------
_GITHUB_PATTERNS = [
    re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)#(?P<num>\d+)$"),
    re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)/pull/(?P<num>\d+)$"),
    re.compile(
        r"^https?://github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)/pull/(?P<num>\d+)/?$"
    ),
]


def _parse_github_ref(pr_id: str) -> tuple[str, str, int] | None:
    for pat in _GITHUB_PATTERNS:
        m = pat.match(pr_id.strip())
        if m:
            return m["owner"], m["repo"], int(m["num"])
    return None


def _gh_request(url: str, accept: str = "application/vnd.github+json") -> Any:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "pr-review-agent"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        raise LookupError(f"GitHub API error {e.code} for {url}: {e.reason}") from e
    except urllib.error.URLError as e:
        raise LookupError(f"GitHub API unreachable: {e.reason}") from e
    if accept.endswith("+json") or accept.endswith("/json"):
        return json.loads(data.decode("utf-8"))
    return data.decode("utf-8", errors="replace")


# Cap per-file diff size so the agent can't be blown up by a 50MB patch.
_MAX_PATCH_CHARS = 20_000
_MAX_FILES = 50


def _fetch_github_pr(owner: str, repo: str, number: int) -> dict[str, Any]:
    base = f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}"
    pr = _gh_request(base)
    files = _gh_request(f"{base}/files?per_page=100")
    files_changed: list[dict[str, Any]] = []
    for f in files[:_MAX_FILES]:
        patch = f.get("patch") or ""
        if len(patch) > _MAX_PATCH_CHARS:
            patch = patch[:_MAX_PATCH_CHARS] + "\n... [truncated] ...\n"
        files_changed.append(
            {
                "path": f.get("filename", "<unknown>"),
                "additions": f.get("additions", 0),
                "deletions": f.get("deletions", 0),
                "diff": patch,
            }
        )
    return {
        "id": f"{owner}/{repo}#{number}",
        "title": pr.get("title", ""),
        "author": (pr.get("user") or {}).get("login", "unknown"),
        "repo": f"{owner}/{repo}",
        "base": (pr.get("base") or {}).get("ref", ""),
        "head": (pr.get("head") or {}).get("ref", ""),
        "url": pr.get("html_url"),
        "files_changed": files_changed,
    }


def fetch_pr_metadata(pr_id: str) -> dict[str, Any]:
    """Return PR metadata + diff for `pr_id`.

    Accepts a fixture id (e.g. ``"PR-101"``) or a GitHub PR reference
    (``owner/repo#123``, ``owner/repo/pull/123``, or the full HTTPS URL).

    Returns a dict with keys: id, title, author, repo, base, head,
    files_changed. ``files_changed`` is a list of
    ``{path, additions, deletions, diff}``.
    """
    if not isinstance(pr_id, str) or not pr_id.strip():
        raise ValueError("pr_id must be a non-empty string")

    gh = _parse_github_ref(pr_id)
    if gh is not None:
        return _fetch_github_pr(*gh)

    pr = _PR_FIXTURES.get(pr_id)
    if pr is None:
        raise LookupError(
            f"Unknown PR id: {pr_id!r}. Use a fixture id (PR-101/PR-202) "
            "or a GitHub ref like 'owner/repo#123'."
        )
    # Return a shallow copy so callers cannot mutate the fixture.
    return {**pr, "files_changed": [dict(f) for f in pr["files_changed"]]}


# ---------------------------------------------------------------------------
# Tool 2: analyze_diff
# ---------------------------------------------------------------------------
# Cheap, deterministic heuristics standing in for a real linter / SAST tool.
_RULES: list[dict[str, Any]] = [
    {
        "id": "SEC001",
        "severity": "high",
        "category": "security",
        "needle": "SELECT * FROM",
        "message": "Possible SQL injection: string-concatenated SQL query.",
    },
    {
        "id": "SEC002",
        "severity": "high",
        "category": "security",
        "needle": "print('password",
        "message": "Sensitive data ('password') logged via print().",
    },
    {
        "id": "STY001",
        "severity": "low",
        "category": "style",
        "needle": "def ",
        "message": "Function defined - ensure it has a docstring and type hints.",
        "soft": True,  # advisory, only fires when no docstring nearby
    },
]


def analyze_diff(files_changed: list[dict[str, Any]]) -> dict[str, Any]:
    """Run lightweight static analysis over a list of changed files.

    Args:
        files_changed: list of {path, diff, ...} entries (as returned by
            `fetch_pr_metadata`).

    Returns:
        {
          "findings": [ {file, line_hint, rule_id, severity, category, message} ],
          "summary": {"high": int, "medium": int, "low": int, "files": int}
        }
    """
    if not isinstance(files_changed, list):
        raise TypeError("files_changed must be a list")

    findings: list[dict[str, Any]] = []
    for f in files_changed:
        path = f.get("path", "<unknown>")
        diff = f.get("diff", "") or ""
        for rule in _RULES:
            if rule["needle"] in diff:
                if rule.get("soft") and ('"""' in diff or "'''" in diff):
                    continue  # docstring present, skip advisory
                # Approximate line hint: first added line containing the needle.
                line_hint = None
                for i, line in enumerate(diff.splitlines(), start=1):
                    if line.startswith("+") and rule["needle"] in line:
                        line_hint = i
                        break
                findings.append(
                    {
                        "file": path,
                        "line_hint": line_hint,
                        "rule_id": rule["id"],
                        "severity": rule["severity"],
                        "category": rule["category"],
                        "message": rule["message"],
                    }
                )

    summary = {
        "high": sum(1 for x in findings if x["severity"] == "high"),
        "medium": sum(1 for x in findings if x["severity"] == "medium"),
        "low": sum(1 for x in findings if x["severity"] == "low"),
        "files": len(files_changed),
    }
    return {"findings": findings, "summary": summary}
