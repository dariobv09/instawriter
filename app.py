"""Public web entrypoint; private handwriting data is not served here."""
import asyncio
import os
from pathlib import Path
import time
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.auth import router as auth_router
from backend.config import (
    get_openai_api_key,
    get_supabase_publishable_key,
    get_supabase_url,
)
from backend.documents import router as documents_router
from backend.fixes import router as fixes_router
from backend.libraries import router as libraries_router
from backend.security import security_middleware
from backend.sheets import router as sheets_router
from backend.worksheet_processing import router as worksheet_router

app = FastAPI(title="InstaWriter", docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(security_middleware)
WEB = Path(__file__).resolve().parent / "web"
app.mount("/assets", StaticFiles(directory=WEB), name="assets")

if os.getenv("INSTAWRITER_LOCAL_DEMO") == "1":
    from backend.local_demo import router as local_demo_router

    app.include_router(local_demo_router)

app.include_router(auth_router)
app.include_router(libraries_router)
app.include_router(sheets_router)
app.include_router(worksheet_router)
app.include_router(documents_router)
app.include_router(fixes_router)


@app.get("/", response_class=HTMLResponse)
async def home():
    return WEB.joinpath("index.html").read_text(encoding="utf-8")


@app.get("/suscripcion", response_class=HTMLResponse)
async def subscription_page():
    return WEB.joinpath("suscripcion.html").read_text(encoding="utf-8")


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n\n"
        "Sitemap: https://instawriter.vercel.app/sitemap.xml\n"
    )


@app.get("/sitemap.xml")
async def sitemap_xml():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url>\n"
        "    <loc>https://instawriter.vercel.app/</loc>\n"
        "    <changefreq>weekly</changefreq>\n"
        "    <priority>1.0</priority>\n"
        "  </url>\n"
        "  <url>\n"
        "    <loc>https://instawriter.vercel.app/suscripcion</loc>\n"
        "    <changefreq>weekly</changefreq>\n"
        "    <priority>0.8</priority>\n"
        "  </url>\n"
        "</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml; charset=utf-8")


@app.get("/api/templates/plantilla.pdf")
async def download_template():
    pdf_path = WEB / "plantilla-instawriter.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Plantilla no disponible.")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="plantilla-instawriter.pdf",
    )


@app.get("/api/templates/pagina-{page_num}.pdf")
async def download_template_page(page_num: int):
    if page_num < 1 or page_num > 5:
        raise HTTPException(status_code=404, detail="Página de plantilla no encontrada.")
    pdf_path = WEB / "templates" / f"pagina-{page_num}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Página de plantilla no disponible.")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"instawriter-pagina-{page_num}.pdf",
    )


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "instawriter"}


_supabase_check = {"expires": 0.0, "code": 503, "status": "not_configured"}
_supabase_lock = asyncio.Lock()


@app.get("/api/health/supabase")
async def supabase_health():
    """Check connectivity only; this does not validate database permissions."""
    async with _supabase_lock:
        if time.monotonic() >= _supabase_check["expires"]:
            url = get_supabase_url()
            key = get_supabase_publishable_key()
            code, status = 503, "not_configured"
            if url.startswith("https://") and key:
                try:
                    async with httpx.AsyncClient(timeout=8) as client:
                        result = await client.get(
                            url + "/auth/v1/settings", headers={"apikey": key}
                        )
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


_openai_check = {"expires": 0.0, "code": 503, "status": "not_configured"}
_openai_lock = asyncio.Lock()


@app.get("/api/health/openai")
async def openai_health():
    """Validate API access without requesting model generation or exposing keys."""
    async with _openai_lock:
        if time.monotonic() >= _openai_check["expires"]:
            key = get_openai_api_key()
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
