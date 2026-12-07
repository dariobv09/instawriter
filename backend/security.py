"""HTTP security headers, same-origin CSRF checks, and sliding-window rate limiting."""
from collections import defaultdict, deque
import time
from urllib.parse import urlparse
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from backend.config import get_app_base_url, is_https_request

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "frame-src 'self'; "
    "object-src 'self'; "
    "connect-src 'self'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)

SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": CSP_POLICY,
}

# (max_requests, window_seconds) per route path
RATE_LIMIT_RULES: dict[str, tuple[int, int]] = {
    "/api/auth/login": (10, 60),
    "/api/auth/signup": (6, 60),
    "/api/auth/forgot-password": (5, 60),
    "/api/auth/reset-password": (10, 60),
    "/api/documents/generate": (20, 60),
    "/api/health/supabase": (15, 60),
    "/api/health/openai": (15, 60),
}


class SlidingWindowLimiter:
    """In-memory per-IP sliding-window rate limiter."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        self._hits.clear()

    def check(self, key: str, ip: str, limit: int, window_s: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_s
        bucket = self._hits[(key, ip)]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(bucket[0] + window_s - now) + 1)
            return False, retry_after
        bucket.append(now)
        return True, 0


rate_limiter = SlidingWindowLimiter()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _origin_of(url: str) -> str:
    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _is_same_origin(request: Request) -> bool:
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return True
    req_origin = _origin_of(source)
    if not req_origin:
        return False
    allowed: set[str] = set()
    base = get_app_base_url(request)
    if base:
        allowed.add(base.lower())
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
    if host:
        allowed.add(f"{proto.lower()}://{host.lower()}")
    return req_origin in allowed


def apply_security_headers(response: Response, request: Request) -> Response:
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    if is_https_request(request):
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


async def security_middleware(request: Request, call_next) -> Response:
    if request.method in STATE_CHANGING_METHODS and not _is_same_origin(request):
        resp = JSONResponse(
            {"detail": "Origen de petición no permitido."},
            status_code=403,
        )
        return apply_security_headers(resp, request)

    rule = RATE_LIMIT_RULES.get(request.url.path)
    if rule is not None:
        limit, window_s = rule
        allowed, retry_after = rate_limiter.check(
            request.url.path, _client_ip(request), limit, window_s
        )
        if not allowed:
            resp = JSONResponse(
                {"detail": "Demasiadas solicitudes. Espera un momento antes de intentarlo de nuevo."},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
            return apply_security_headers(resp, request)

    response = await call_next(request)
    return apply_security_headers(response, request)
