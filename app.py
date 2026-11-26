"""Public web entrypoint; private handwriting data is not served here."""
import os
import time
import asyncio
import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="InstaWriter", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/", response_class=HTMLResponse)
async def home():
    return """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>InstaWriter</title>
<style>
body { margin:0; background:#faf9f6; color:#202820; font-family:system-ui,sans-serif; }
main { max-width:680px; margin:15vh auto; padding:32px; }
h1 { font-size:clamp(38px,8vw,64px); letter-spacing:-2px; }
p { font-size:19px; line-height:1.6; }
.status { color:#53614f; font-size:15px; }
</style></head><body><main>
<p class="status">En preparación</p><h1>InstaWriter</h1>
<p>Tus palabras, con tu propia letra.</p>
<p>Estamos preparando el editor y la creación de documentos personalizados.</p>
</main></body></html>"""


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
