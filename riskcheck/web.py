"""The website and its API."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .changes import UnreadableDiff
from .cleanup import RUFF_SETTINGS
from .github import CannotDownload
from .review import NotUnderstood, review

HERE = Path(__file__).parent
LIBRARY_SITE = "https://cdn.jsdelivr.net"  # where the page loads its font and clean-up library from
CONTENT_RULES = [
    "default-src 'none'",
    f"script-src 'self' {LIBRARY_SITE} 'wasm-unsafe-eval'",
    "style-src 'self'",
    f"font-src {LIBRARY_SITE}",
    "img-src 'self' data:",
    f"connect-src 'self' {LIBRARY_SITE}",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
]
SAFETY_HEADERS = {
    "Content-Security-Policy": "; ".join(CONTENT_RULES),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

app = FastAPI(title="AI code risk checker", docs_url=None, redoc_url=None)


class CheckRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2_000_000)


@app.middleware("http")
async def add_safety_headers(request, call_next):
    response = await call_next(request)
    response.headers.update(SAFETY_HEADERS)
    return response


@app.post("/api/check")
def check(request: CheckRequest) -> dict:
    try:
        return review(request.text)
    except (UnreadableDiff, CannotDownload, NotUnderstood) as problem:
        raise HTTPException(422, str(problem)) from problem


@app.get("/api/about")
def about() -> JSONResponse:
    """How the model was tested, and the clean-up settings the page uses."""
    results = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
    return JSONResponse({"results": results, "ruff_settings": RUFF_SETTINGS})


app.mount("/", StaticFiles(directory=HERE / "site", html=True))
