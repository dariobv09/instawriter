"""Public web entrypoint; private handwriting data is not served here."""
import os
import time
import asyncio
from pathlib import Path
import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="InstaWriter", docs_url=None, redoc_url=None, openapi_url=None)
WEB = Path(__file__).resolve().parent / "web"
app.mount("/assets", StaticFiles(directory=WEB), name="assets")


@app.get("/", response_class=HTMLResponse)
async def home():
    return WEB.joinpath("index.html").read_text(encoding="utf-8")


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "instawriter"}


_supabase_check = {"expires": 0, "code": 503, "status": "not_configured"}
_supabase_lock = asyncio.Lock()


@app.get("/api/health/supabase")
async def supabase_health():
    """Check connectivity only; this does not validate database permissions."""
    async with _supabase_lock:
        if time.monotonic() >= _supabase_check["expires"]:
            url = os.getenv("SUPABASE_URL", "").rstrip("/")
            key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
            code, status = 503, "not_configured"
            if url.startswith("https://") and key:
                try:
                    async with httpx.AsyncClient(timeout=8) as client:
                        result = await client.get(url + "/auth/v1/settings", headers={"apikey": key})
                    if result.status_code == 200:
                        code, status = 200, "connected"
                    else:
                        status = "connection_failed"
                except httpx.HTTPError:
                    status = "connection_failed"
            _supabase_check.update(expires=time.monotonic() + 60, code=code, status=status)
        return JSONResponse(
            {"service": "supabase", "status": _supabase_check["status"]},
            status_code=_supabase_check["code"],
            headers={"Cache-Control": "no-store"},
        )


_openai_check = {"expires": 0, "code": 503, "status": "not_configured"}
_openai_lock = asyncio.Lock()


@app.get("/api/health/openai")
async def openai_health():
    """Validate API access without requesting model generation or exposing keys."""
    async with _openai_lock:
        if time.monotonic() >= _openai_check["expires"]:
            key = os.getenv("OPENAI_API_KEY", "").strip()
            code, status = 503, "not_configured"
            if key:
                try:
                    async with httpx.AsyncClient(timeout=8) as client:
                        result = await client.get(
                            "https://api.openai.com/v1/models",
                            headers={"Authorization": "Bearer " + key},
                        )
                    if result.status_code == 200:
                        code, status = 200, "connected"
                    elif result.status_code in (401, 403):
                        status = "authentication_or_permission_failed"
                    else:
                        status = "connection_failed"
                except httpx.HTTPError:
                    status = "connection_failed"
            _openai_check.update(expires=time.monotonic() + 60, code=code, status=status)
        return JSONResponse(
            {"service": "openai", "status": _openai_check["status"]},
            status_code=_openai_check["code"],
            headers={"Cache-Control": "no-store"},
        )
