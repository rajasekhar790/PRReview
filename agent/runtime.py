"""AgentCore Runtime entrypoint for the PR Review mini-agent.

When deployed to AWS Bedrock AgentCore Runtime, the `bedrock-agentcore`
SDK discovers `app` (a `BedrockAgentCoreApp`) and routes invocations to
the function decorated with `@app.entrypoint`.

For local development the file is also runnable directly:

    # Stdin/stdout JSON:
    echo '{"pr_id":"PR-101"}' | python -m agent.runtime

    # Or from a file:
    python -m agent.runtime examples/input.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Load .env from the project root (two levels up from this file) so
# GITHUB_TOKEN, AWS_ACCESS_KEY_ID, etc. are available before any SDK
# or tool code runs.  A missing .env is silently ignored.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
except ImportError:  # python-dotenv not installed - skip silently
    pass

from .workflow import run_pr_review

# ---------------------------------------------------------------------------
# AgentCore Runtime wiring (optional dependency).
# ---------------------------------------------------------------------------
try:  # pragma: no cover - exercised only in AgentCore deployments.
    from bedrock_agentcore.runtime import BedrockAgentCoreApp

    app = BedrockAgentCoreApp()

    @app.entrypoint
    def invoke(payload: dict[str, Any]) -> dict[str, Any]:
        """AgentCore Runtime entrypoint."""
        return run_pr_review(payload)

except ImportError:  # Local dev: SDK not installed - that's fine.
    app = None

    def invoke(payload: dict[str, Any]) -> dict[str, Any]:
        """Local entrypoint with the same contract as the AgentCore one."""
        return run_pr_review(payload)


# ---------------------------------------------------------------------------
# CLI runner.
# ---------------------------------------------------------------------------
def _read_payload(argv: list[str]) -> dict[str, Any]:
    if len(argv) > 1:
        with open(argv[1], "r", encoding="utf-8") as fh:
            return json.load(fh)
    data = sys.stdin.read().strip()
    if not data:
        raise SystemExit(
            "No input provided. Pass a JSON file path or pipe JSON via stdin."
        )
    return json.loads(data)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    payload = _read_payload(argv)
    result = invoke(payload)
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    if app is not None and "--serve" in sys.argv:  # pragma: no cover
        app.run()
    else:
        raise SystemExit(main())
