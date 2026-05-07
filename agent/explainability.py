"""Explainability helpers - build a human-readable trace + rationale.

The trace records every step the workflow took (including each MCP tool
call, its arguments, and a short description of why it was invoked).
This is what makes the agent's decisions auditable.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TraceStep:
    step: int
    name: str
    rationale: str
    tool: str | None = None
    args: dict[str, Any] | None = None
    result_preview: str | None = None
    started_at: float = field(default_factory=time.time)


class Tracer:
    """Append-only trace collector."""

    def __init__(self) -> None:
        self._steps: list[TraceStep] = []

    def add(
        self,
        name: str,
        rationale: str,
        tool: str | None = None,
        args: dict[str, Any] | None = None,
        result: Any = None,
    ) -> None:
        preview: str | None = None
        if result is not None:
            preview = repr(result)
            if len(preview) > 240:
                preview = preview[:237] + "..."
        self._steps.append(
            TraceStep(
                step=len(self._steps) + 1,
                name=name,
                rationale=rationale,
                tool=tool,
                args=args,
                result_preview=preview,
            )
        )

    def to_list(self) -> list[dict[str, Any]]:
        return [
            {
                "step": s.step,
                "name": s.name,
                "rationale": s.rationale,
                "tool": s.tool,
                "args": s.args,
                "result_preview": s.result_preview,
            }
            for s in self._steps
        ]


def build_explanation(
    decision: str,
    findings: list[dict[str, Any]],
    tools_called: list[str],
) -> str:
    """Produce a short, human-readable rationale for the decision."""
    high = sum(1 for f in findings if f.get("severity") == "high")
    med = sum(1 for f in findings if f.get("severity") == "medium")
    low = sum(1 for f in findings if f.get("severity") == "low")
    tools_str = ", ".join(tools_called) if tools_called else "none"
    if decision == "request_changes":
        reason = (
            f"Found {high} high, {med} medium, {low} low severity issue(s); "
            "high-severity issues block approval."
        )
    elif decision == "comment":
        reason = (
            f"Found {high} high, {med} medium, {low} low severity issue(s); "
            "leaving advisory comments without blocking."
        )
    else:
        reason = "No blocking issues detected by static analysis."
    return f"Decision={decision}. {reason} Tools used: {tools_str}."
