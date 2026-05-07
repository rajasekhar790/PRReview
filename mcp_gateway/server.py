"""AgentCore Gateway - MCP server exposing PR Review tools.

Run locally over stdio:
    python -m mcp_gateway.server

In an AgentCore Gateway deployment, this module is the MCP target the
gateway proxies to. The two tools below match the stubs declared in
`mcp_gateway/tools.py`.
"""
from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .tools import analyze_diff as _analyze_diff
from .tools import fetch_pr_metadata as _fetch_pr_metadata

mcp = FastMCP("pr-review-gateway")


@mcp.tool()
def fetch_pr_metadata(pr_id: str) -> dict[str, Any]:
    """Fetch PR metadata + unified diff for the given pr_id (e.g. "PR-101")."""
    return _fetch_pr_metadata(pr_id)


@mcp.tool()
def analyze_diff(files_changed: list[dict[str, Any]]) -> dict[str, Any]:
    """Run static-analysis heuristics over the changed files and return findings."""
    return _analyze_diff(files_changed)


def main() -> None:
    mcp.run()  # stdio transport by default


if __name__ == "__main__":
    main()
