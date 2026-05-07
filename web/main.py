from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from agent.guardrails import GuardrailError
from agent.workflow import run_pr_review

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="PR Review Mini-Agent UI", version="0.1.0")


class ReviewRequest(BaseModel):
    pr_id: str = Field(..., description="Fixture id or GitHub PR reference")
    requester: str = Field(default="web-user", max_length=128)


@app.get("/")
def home(request: Request):
    return templates.TemplateResponse(request, "index.html", {})


@app.post("/api/review")
def review(payload: ReviewRequest) -> dict[str, Any]:
    try:
        return run_pr_review(payload.model_dump())
    except GuardrailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.exception_handler(Exception)
def unhandled(_: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "detail": str(exc)},
    )
