"""Input/output guardrails for the PR Review agent.

Guardrails are deliberately small and deterministic so they can be unit
tested. They run before and after the workflow:

  * `validate_input`  - schema + safe-string checks on the user payload.
  * `validate_output` - redacts secrets and enforces a structural contract
                        on the review the agent emits.
"""
from __future__ import annotations

import re
from typing import Any

# Patterns that should never appear verbatim in agent output.
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("generic_api_key", re.compile(r"(?i)api[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}")),
    ("password_assignment", re.compile(r"(?i)password\s*[:=]\s*['\"]?\S{4,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

# Allows fixture ids ("PR-101") AND GitHub PR refs:
#   owner/repo#123 | owner/repo/pull/123 | https://github.com/owner/repo/pull/123
_ALLOWED_PR_ID = re.compile(
    r"^(?:"
    r"[A-Za-z0-9_\-]{1,64}"                                     # fixture id
    r"|[\w.\-]{1,64}/[\w.\-]{1,64}#\d{1,10}"                    # owner/repo#N
    r"|[\w.\-]{1,64}/[\w.\-]{1,64}/pull/\d{1,10}"               # owner/repo/pull/N
    r"|https?://github\.com/[\w.\-]{1,64}/[\w.\-]{1,64}/pull/\d{1,10}/?"
    r")$"
)


class GuardrailError(ValueError):
    """Raised when a guardrail rejects a payload."""


def validate_input(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate the agent input. Returns a normalized payload.

    Required shape:
        {"pr_id": "<string>", "requester": "<optional string>"}
    """
    if not isinstance(payload, dict):
        raise GuardrailError("input must be a JSON object")

    pr_id = payload.get("pr_id")
    if not isinstance(pr_id, str) or not _ALLOWED_PR_ID.match(pr_id):
        raise GuardrailError(
            "pr_id must be a fixture id (e.g. 'PR-101') or a GitHub PR "
            "reference like 'owner/repo#123', 'owner/repo/pull/123', or "
            "'https://github.com/owner/repo/pull/123' (got %r)" % (pr_id,)
        )

    requester = payload.get("requester", "anonymous")
    if not isinstance(requester, str) or len(requester) > 128:
        raise GuardrailError("requester must be a string up to 128 chars")

    return {"pr_id": pr_id, "requester": requester}


def _redact(text: str) -> tuple[str, list[str]]:
    """Redact known secret patterns. Returns (clean_text, hits)."""
    hits: list[str] = []
    clean = text
    for name, pat in _SECRET_PATTERNS:
        if pat.search(clean):
            hits.append(name)
            clean = pat.sub(f"[REDACTED:{name}]", clean)
    return clean, hits


def validate_output(review: dict[str, Any]) -> dict[str, Any]:
    """Enforce output contract and redact secrets in free-form fields.

    Adds a `guardrails` block describing what the guardrail did so the
    caller has an auditable record.
    """
    if not isinstance(review, dict):
        raise GuardrailError("output must be a JSON object")
    for key in ("decision", "summary", "findings", "explanation"):
        if key not in review:
            raise GuardrailError(f"output missing required key: {key}")
    if review["decision"] not in {"approve", "request_changes", "comment"}:
        raise GuardrailError(
            "decision must be one of approve|request_changes|comment"
        )

    redactions: list[str] = []
    for field in ("summary", "explanation"):
        clean, hits = _redact(str(review[field]))
        review[field] = clean
        redactions.extend(hits)

    # Redact inside finding messages too.
    for f in review.get("findings", []):
        if isinstance(f, dict) and "message" in f:
            clean, hits = _redact(str(f["message"]))
            f["message"] = clean
            redactions.extend(hits)

    review["guardrails"] = {
        "input_validated": True,
        "output_validated": True,
        "redactions": sorted(set(redactions)),
    }
    return review
