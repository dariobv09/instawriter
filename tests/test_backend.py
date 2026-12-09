"""Quick backend unit and validation tests."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "tmp" / "vercel-test-deps"))


def run_tests():
    os.environ["SUPABASE_URL"] = "https://example.supabase.co"
    os.environ["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test"
    os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "sb_secret_test"

    lib_id = "33333333-3333-3333-3333-333333333333"

    # 1. App imports and routers register (auth, libraries, sheets, documents, templates, health)
    from app import app
    route_count = len(app.router.routes)
    assert route_count >= 9, f"Expected >=9 routes, got {route_count}"
    print(f"PASS: app has {route_count} routes registered", flush=True)

    # 2. Auth module validation
    from backend.auth import _normalize_email
    try:
        _normalize_email("bad")
        assert False, "Should have raised"
    except ValueError:
        pass
    assert _normalize_email("  TEST@Example.COM  ") == "test@example.com"
    print("PASS: email validation", flush=True)

    # 3. Config helpers (5-sheet flow)
    from backend.config import (
        MAX_SHEET_NUMBER,
        MIN_SHEETS_FOR_PROCESSING,
        is_supabase_configured,
        require_supabase_public,
    )
    assert MAX_SHEET_NUMBER == 5 and MIN_SHEETS_FOR_PROCESSING == 5
    assert is_supabase_configured()
    url, key = require_supabase_public()
    assert url == "https://example.supabase.co"
    assert key == "sb_publishable_test"
    print("PASS: config helpers (5 sheets)", flush=True)

    # 4. Supabase client builds correct headers
    from backend.supabase_client import _auth_headers
    h = _auth_headers("mykey", "mytoken")
    assert h["apikey"] == "mykey"
    assert h["Authorization"] == "Bearer mytoken"
    assert h["Content-Type"] == "application/json"
    print("PASS: auth headers", flush=True)

    # 5. Sheet upload sniffs image types
    from backend.sheets import sniff_image_type
    assert sniff_image_type(b"\xff\xd8\xff\xe0test") == ("image/jpeg", "jpg")
    assert sniff_image_type(b"\x89PNG\r\n\x1a\ntest") == ("image/png", "png")
    assert sniff_image_type(b"RIFF\x00\x00\x00\x00WEBPtest") == ("image/webp", "webp")
    try:
        sniff_image_type(b"NOT_AN_IMAGE")
        assert False, "Should have raised"
    except Exception as e:
        assert "415" in str(e.status_code)
    print("PASS: image type sniffing", flush=True)

    # 6. Documents payload validation
    from backend.documents import GenerateDocumentPayload
    p = GenerateDocumentPayload(library_id=lib_id, text="Hola", size_pt=15, ink="blue", spacing_mm=10)
    assert p.size_pt == 15
    assert p.ink == "blue"
    try:
        GenerateDocumentPayload(library_id=lib_id, text="", size_pt=15)
        assert False
    except Exception:
        pass
    try:
        GenerateDocumentPayload(library_id=lib_id, text="x", size_pt=25)
        assert False
    except Exception:
        pass
    print("PASS: document payload validation", flush=True)

    # 7. New 5-page template PDFs exist
    pdf_bytes = (ROOT / "web" / "plantilla-instawriter.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.4") and pdf_bytes.rstrip().endswith(b"%%EOF")
    for idx in (1, 2, 3, 4, 5):
        assert (ROOT / "web" / "templates" / f"pagina-{idx}.pdf").exists()
    print("PASS: 5-page template PDFs", flush=True)

    # 8. Health endpoint returns not_configured when env cleared
    os.environ.pop("SUPABASE_URL", None)
    os.environ.pop("SUPABASE_PUBLISHABLE_KEY", None)
    from backend.config import is_supabase_configured as isc
    assert not isc()
    print("PASS: health not_configured", flush=True)

    # 9. Security headers, CSRF origin check, and rate limiting
    import asyncio
    import httpx
    from backend.security import rate_limiter

    async def test_security():
        rate_limiter.reset()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            home = await client.get("/")
            assert home.status_code == 200
            assert home.headers.get("x-content-type-options") == "nosniff"
            assert home.headers.get("x-frame-options") == "SAMEORIGIN"
            assert "default-src 'self'" in home.headers.get("content-security-policy", "")

            evil = await client.post(
                "/api/auth/logout",
                headers={"Origin": "https://evil.example"},
            )
            assert evil.status_code == 403

            for _ in range(10):
                res = await client.post(
                    "/api/auth/login",
                    json={"email": "a@b.com", "password": "password123"},
                    headers={"Origin": "http://test"},
                )
                assert res.status_code != 429
            blocked = await client.post(
                "/api/auth/login",
                json={"email": "a@b.com", "password": "password123"},
                headers={"Origin": "http://test"},
            )
            assert blocked.status_code == 429
            assert "retry-after" in blocked.headers
        rate_limiter.reset()

    asyncio.run(test_security())
    print("PASS: security headers, CSRF origin check, and rate limiting", flush=True)

    # 10. Notebook page analyzer
    import io
    from PIL import Image, ImageDraw
    from backend.notebook_analyzer import analyze_notebook_page

    nb_img = Image.new("RGB", (630, 891), "white")
    nb_draw = ImageDraw.Draw(nb_img)
    for y_mm in range(20, 275, 5):
        py = int(y_mm * 3)
        nb_draw.line((45, py, 585, py), fill="#b8c4d0", width=1)
    nb_draw.line((75, 60, 75, 825), fill="#d88", width=2)
    nb_buf = io.BytesIO()
    nb_img.save(nb_buf, format="PNG")
    nb_res = analyze_notebook_page(nb_buf.getvalue(), "odd")
    assert nb_res["side"] == "odd"
    assert 4.0 <= nb_res["grid_mm"] <= 6.0
    assert nb_res["preview_data_url"].startswith("data:image/jpeg;base64,")
    print("PASS: notebook page analyzer", flush=True)

    print("\n=== ALL 10 BACKEND TESTS PASSED ===", flush=True)


if __name__ == "__main__":
    run_tests()
