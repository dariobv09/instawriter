"""Environment configuration and validation constants for InstaWriter."""
import os
from fastapi import HTTPException, Request

MAX_SHEET_BYTES = 15 * 1024 * 1024
ALLOWED_SHEET_MIME = frozenset({"image/jpeg", "image/png", "image/webp"})
MIN_SHEET_NUMBER = 1
MAX_SHEET_NUMBER = 6
MIN_SHEETS_FOR_PROCESSING = 5
MAX_TEXT_CHARS = 50_000

ACCESS_COOKIE = "iw_access_token"
REFRESH_COOKIE = "iw_refresh_token"


def get_supabase_url() -> str:
    return os.getenv("SUPABASE_URL", "").strip().rstrip("/")


def get_supabase_publishable_key() -> str:
    return os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()


def get_supabase_service_key() -> str:
    return (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.getenv("SUPABASE_SECRET_KEY", "").strip()
    )


def get_openai_api_key() -> str:
    return os.getenv("OPENAI_API_KEY", "").strip()


def is_supabase_configured() -> bool:
    url = get_supabase_url()
    return url.startswith("https://") and bool(get_supabase_publishable_key())


def require_supabase_public() -> tuple[str, str]:
    url = get_supabase_url()
    key = get_supabase_publishable_key()
    if not url.startswith("https://") or not key:
        raise HTTPException(
            status_code=503,
            detail="Supabase no está configurado en el servidor.",
        )
    return url, key


def require_supabase_service() -> tuple[str, str]:
    url = get_supabase_url()
    key = get_supabase_service_key()
    if not url.startswith("https://") or not key:
        raise HTTPException(
            status_code=503,
            detail="Falta SUPABASE_SERVICE_ROLE_KEY en el servidor para esta operación.",
        )
    return url, key


def get_app_base_url(request: Request | None = None) -> str:
    configured = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    if request is not None:
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("x-forwarded-host") or request.headers.get("host")
        if host:
            return f"{proto}://{host}"
    return ""


def is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"
