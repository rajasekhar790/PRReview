"""Smoke tests for the PR Review workflow + guardrails."""
from __future__ import annotations

import pytest

from agent.guardrails import GuardrailError, validate_input, validate_output
from agent.workflow import run_pr_review


def test_workflow_request_changes_on_insecure_pr():
    out = run_pr_review({"pr_id": "PR-101", "requester": "alice"})
    assert out["decision"] == "request_changes"
    assert "fetch_pr_metadata" in out["tools_called"]
    assert "analyze_diff" in out["tools_called"]
    assert any(f["rule_id"] == "SEC001" for f in out["findings"])
    assert out["guardrails"]["output_validated"] is True
    # Trace must include both tool calls.
    tools_in_trace = [s["tool"] for s in out["trace"] if s["tool"]]
    assert tools_in_trace == ["fetch_pr_metadata", "analyze_diff"]


def test_workflow_approves_clean_pr():
    out = run_pr_review({"pr_id": "PR-202"})
    assert out["decision"] == "approve"
    assert out["findings"] == []


def test_input_guardrail_rejects_bad_pr_id():
    with pytest.raises(GuardrailError):
        validate_input({"pr_id": "../etc/passwd"})


def test_input_guardrail_accepts_github_refs():
    for ref in [
        "octocat/Hello-World#42",
        "octocat/Hello-World/pull/42",
        "https://github.com/octocat/Hello-World/pull/42",
    ]:
        assert validate_input({"pr_id": ref})["pr_id"] == ref


def test_workflow_uses_github_when_ref_passed(monkeypatch):
    """The workflow must route a GitHub ref to the GitHub fetcher."""
    from mcp_gateway import tools

    captured = {}

    def fake_fetch(owner, repo, number):
        captured["args"] = (owner, repo, number)
        return {
            "id": f"{owner}/{repo}#{number}",
            "title": "demo",
            "author": "octocat",
            "repo": f"{owner}/{repo}",
            "base": "main",
            "head": "feat",
            "url": f"https://github.com/{owner}/{repo}/pull/{number}",
            "files_changed": [
                {"path": "a.py", "additions": 1, "deletions": 0, "diff": "+x = 1\n"}
            ],
        }

    monkeypatch.setattr(tools, "_fetch_github_pr", fake_fetch)
    out = run_pr_review({"pr_id": "octocat/Hello-World#42"})
    assert captured["args"] == ("octocat", "Hello-World", 42)
    assert out["pr_id"] == "octocat/Hello-World#42"
    assert out["decision"] == "approve"


def test_output_guardrail_redacts_secrets():
    review = {
        "decision": "comment",
        "summary": "leaked AKIAABCDEFGHIJKLMNOP in logs",
        "findings": [],
        "explanation": "password=hunter2 was printed",
    }
    out = validate_output(review)
    assert "AKIA" not in out["summary"]
    assert "hunter2" not in out["explanation"]
    assert set(out["guardrails"]["redactions"]) >= {"aws_access_key", "password_assignment"}
