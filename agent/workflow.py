"""PR Review workflow.

Orchestrates the agent's reasoning loop:

  1. Validate input via guardrails.
  2. Call MCP tool `fetch_pr_metadata` to retrieve the PR + diff.
  3. Call MCP tool `analyze_diff` to get static-analysis findings.
  4. Decide approve / request_changes / comment.
  5. Build an explainability trace + human-readable rationale.
  6. Validate output via guardrails (redaction + schema).

The workflow takes a `tool_caller` so it can be wired to either:
  * an in-process call into `mcp_gateway.tools` (default, used for tests
    and for the standalone runtime), or
  * a real MCP client session talking to the Gateway server.
"""
from __future__ import annotations

from typing import Any, Callable

from mcp_gateway import tools as local_tools

from .explainability import Tracer, build_explanation
from .guardrails import validate_input, validate_output

ToolCaller = Callable[[str, dict[str, Any]], Any]


def _default_tool_caller(name: str, args: dict[str, Any]) -> Any:
    """In-process fallback that dispatches to `mcp_gateway.tools`."""
    fn = getattr(local_tools, name, None)
    if fn is None:
        raise LookupError(f"Unknown tool: {name}")
    return fn(**args)


def _decide(findings: list[dict[str, Any]]) -> str:
    severities = {f.get("severity") for f in findings}
    if "high" in severities:
        return "request_changes"
    if "medium" in severities or "low" in severities:
        return "comment"
    return "approve"


def run_pr_review(
    payload: dict[str, Any],
    tool_caller: ToolCaller | None = None,
) -> dict[str, Any]:
    """Execute the PR review workflow and return a guardrail-validated result."""
    call = tool_caller or _default_tool_caller
    tracer = Tracer()
    tools_called: list[str] = []

    # 1. Input guardrail.
    clean = validate_input(payload)
    tracer.add(
        "input_guardrail",
        rationale="Validate pr_id format and requester field before tool use.",
    )

    # 2. Tool call: fetch_pr_metadata (REQUIRED tool call).
    pr = call("fetch_pr_metadata", {"pr_id": clean["pr_id"]})
    tools_called.append("fetch_pr_metadata")
    tracer.add(
        "fetch_pr_metadata",
        rationale="Need PR title, author, and diff to review the change.",
        tool="fetch_pr_metadata",
        args={"pr_id": clean["pr_id"]},
        result={"files": [f["path"] for f in pr.get("files_changed", [])]},
    )

    # 3. Tool call: analyze_diff.
    analysis = call("analyze_diff", {"files_changed": pr["files_changed"]})
    tools_called.append("analyze_diff")
    tracer.add(
        "analyze_diff",
        rationale="Run static-analysis heuristics over the diff for security/style issues.",
        tool="analyze_diff",
        args={"files_changed": f"<{len(pr['files_changed'])} files>"},
        result=analysis.get("summary"),
    )

    # 4. Decision.
    findings = analysis.get("findings", [])
    decision = _decide(findings)
    tracer.add(
        "decide",
        rationale="Map finding severities to a review decision.",
        result={"decision": decision},
    )

    # 5. Build summary + explanation.
    summary = (
        f"PR {pr['id']} by {pr['author']} - '{pr['title']}': "
        f"{len(pr['files_changed'])} file(s), "
        f"{analysis['summary']['high']}H/{analysis['summary']['medium']}M/"
        f"{analysis['summary']['low']}L findings."
    )
    explanation = build_explanation(decision, findings, tools_called)

    review: dict[str, Any] = {
        "pr_id": pr["id"],
        "decision": decision,
        "summary": summary,
        "findings": findings,
        "explanation": explanation,
        "tools_called": tools_called,
        "trace": tracer.to_list(),
    }

    # 6. Output guardrail (adds review["guardrails"]).
    return validate_output(review)
