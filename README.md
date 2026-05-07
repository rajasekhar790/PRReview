# PR Review Mini-Agent (AgentCore)

A small, runnable example of an **AgentCore Runtime** agent that performs an
automated **Pull Request review** by calling tools exposed through an
**AgentCore Gateway MCP server**.

It satisfies the assignment requirements:

| Requirement                                | Where                                                                   |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| 1. PR Review workflow                      | [agent/workflow.py](agent/workflow.py)                                  |
| 2. Two MCP tools                           | [mcp_gateway/tools.py](mcp_gateway/tools.py) + [mcp_gateway/server.py](mcp_gateway/server.py) |
| 3. Agent calls at least one tool           | Workflow always calls **both** `fetch_pr_metadata` and `analyze_diff`   |
| 4. Guardrails + explainability             | [agent/guardrails.py](agent/guardrails.py), [agent/explainability.py](agent/explainability.py) |
| 5. README with run + invoke steps          | this file                                                               |
| 6. `examples/input.json` + `examples/output.json` | [examples/input.json](examples/input.json), [examples/output.json](examples/output.json) |

## Architecture

```
   ┌─────────────────────────┐
   │  AgentCore Runtime      │   agent/runtime.py
   │  ─ entrypoint(payload)  │
   └────────────┬────────────┘
                │
         run_pr_review()         agent/workflow.py
                │
   ┌────────────▼─────────────┐
   │  Guardrails (in)         │  agent/guardrails.py
   ├──────────────────────────┤
   │  Tool: fetch_pr_metadata │──► AgentCore Gateway (MCP)
   │  Tool: analyze_diff      │──► mcp_gateway/server.py
   ├──────────────────────────┤
   │  Decision + Explanation  │  agent/explainability.py
   ├──────────────────────────┤
   │  Guardrails (out)        │  redacts secrets, validates schema
   └──────────────────────────┘
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run the MCP Gateway

The gateway is an MCP server exposing two tools (`fetch_pr_metadata`,
`analyze_diff`). It speaks MCP over stdio, which is what AgentCore Gateway
proxies expect.

```bash
python -m mcp_gateway.server
```

You can also probe it with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector python -m mcp_gateway.server
```

## Invoke the agent

The runtime accepts a JSON payload `{"pr_id": "...", "requester": "..."}`
either via a file argument or via stdin.

```bash
# From the example file
python -m agent.runtime examples/input.json

# Or piped
echo '{"pr_id":"PR-202"}' | python -m agent.runtime
```

## Run the FastAPI UI

The project includes a web UI that calls the same workflow and renders the
full JSON output (decision, findings, guardrails, trace).

Start the web app:

```bash
uvicorn web.main:app --reload --host 127.0.0.1 --port 8000
```

Open:

```text
http://127.0.0.1:8000
```

From the UI, enter one of the same PR ids used by the CLI:

- `PR-101` (insecure fixture)
- `PR-202` (clean fixture)
- `owner/repo#123` (real GitHub PR)

The UI sends `POST /api/review` with payload
`{"pr_id":"...","requester":"..."}` and displays the response.

For a clean PR (`PR-202`) the decision is `approve`. For the insecure
`PR-101` fixture the decision is `request_changes` because the static
analysis tool flags a SQL-injection and a logged password.

### Reviewing a real GitHub PR

`fetch_pr_metadata` accepts any of these `pr_id` formats and calls the
GitHub REST API:

| Format                                              | Example                                              |
| --------------------------------------------------- | ---------------------------------------------------- |
| `owner/repo#NUMBER`                                 | `octocat/Hello-World#42`                             |
| `owner/repo/pull/NUMBER`                            | `octocat/Hello-World/pull/42`                        |
| `https://github.com/owner/repo/pull/NUMBER`         | `https://github.com/octocat/Hello-World/pull/42`     |

Set `GITHUB_TOKEN` for private repos and to lift the 60 req/hour
anonymous rate limit. A fine-grained PAT with **Pull requests: Read** on
the target repo is enough.

```bash
export GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# One-off invocation:
echo '{"pr_id":"octocat/Hello-World#42","requester":"me"}' \
  | python -m agent.runtime

# Or commit a payload file and invoke it:
cat > examples/github_input.json <<'EOF'
{"pr_id": "octocat/Hello-World/pull/42", "requester": "me"}
EOF
python -m agent.runtime examples/github_input.json
```

The workflow will:

1. Validate the ref via the input guardrail.
2. Call `fetch_pr_metadata` -> `GET /repos/{owner}/{repo}/pulls/{n}` and
   `/files`. Per-file patches are capped at 20 KB and the request is
   limited to the first 50 changed files to keep the agent bounded.
3. Call `analyze_diff` over the returned `files_changed` and emit a
   review with the same schema (`decision`, `findings`, `explanation`,
   `trace`, `guardrails`) as the fixture runs.

### Deploying to AWS Bedrock AgentCore Runtime

`agent/runtime.py` defines a `BedrockAgentCoreApp` and an `@app.entrypoint`
when the `bedrock-agentcore` SDK is installed. Configure & launch with the
AgentCore CLI:

Both SDKs are pinned in [requirements.txt](requirements.txt), so `pip install -r requirements.txt` already installs the `agentcore` CLI.

```bash
agentcore configure --entrypoint agent/runtime.py
agentcore deploy            # formerly `launch`
agentcore invoke '{"pr_id":"PR-101"}'
```

For a hot-reloading local server (no AWS round-trip):

```bash
agentcore dev --entrypoint agent/runtime.py
```

## Tests

```bash
pip install pytest
pytest -q
```

## Guardrails

Implemented in [agent/guardrails.py](agent/guardrails.py):

- **Input** - rejects malformed payloads; `pr_id` must be either a fixture id
  (`PR-101`) or a GitHub PR reference
  (`owner/repo#123`, `owner/repo/pull/123`, full GitHub pull URL);
  `requester` is bounded to 128 chars.
- **Output** - enforces a strict schema (`decision`, `summary`, `findings`,
  `explanation`) and redacts AWS access keys, generic API keys, password
  assignments, and PEM private-key blocks before the result leaves the
  agent. Every redaction is recorded under `guardrails.redactions` for
  auditing.

## Explainability

Every workflow run includes:

- `tools_called` - ordered list of tool names invoked.
- `trace` - per-step record with `name`, `rationale`, `tool`, `args`, and a
  truncated `result_preview`.
- `explanation` - human-readable rationale tying findings to the decision.

This makes the agent's behaviour reproducible and reviewable - a reviewer
can see *what* the agent decided, *which tools* it used to decide, and
*why* in a single JSON object.

## Repository layout

```
agent/
  runtime.py          # AgentCore Runtime entrypoint + CLI
  workflow.py         # PR Review orchestration
  guardrails.py       # input/output validation + secret redaction
  explainability.py   # Tracer + rationale builder
mcp_gateway/
  server.py           # FastMCP server exposing the two tools
  tools.py            # Pure-Python tool implementations + fixtures
web/
  main.py             # FastAPI app + review API endpoint
  templates/
    index.html        # Browser UI for submitting PR ids
examples/
  input.json
  output.json
tests/
  test_workflow.py
requirements.txt
```
