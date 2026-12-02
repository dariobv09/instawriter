"""Quick backend unit and validation tests."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "tmp" / "vercel-test-deps"))

import httpx
from backend.pdf_engine import MissingGlyphError, _parse_blocks


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.content = b"" if payload is None else json.dumps(payload).encode()
    def json(self):
        return self._payload


def run_tests():
    os.environ["SUPABASE_URL"] = "https://example.supabase.co"
    os.environ["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test"
    os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "sb_secret_test"

    user_a = "11111111-1111-1111-1111-111111111111"
    lib_id = "33333333-3333-3333-3333-333333333333"

    # 1. Block parser
    blocks = _parse_blocks("1\n\nPrimera línea\n\n2\n\nSegunda línea")
    assert blocks == [("numero", "1"), ("parrafo", "Primera línea"), ("numero", "2"), ("parrafo", "Segunda línea")]
    print("PASS: block parser", flush=True)

    # 2. MissingGlyphError
    err = MissingGlyphError(["ñ", "á"])
    assert "ñ" in str(err)
    assert err.missing_chars == ["ñ", "á"]
    print("PASS: MissingGlyphError", flush=True)

    # 3. App imports and routers register
    from app import app, _supabase_check
    route_count = len(app.router.routes)
    assert route_count >= 9, f"Expected >=9 routes, got {route_count}"
    from backend.processing import ProcessRequest
    assert ProcessRequest().run_in_background is False
    print(f"PASS: app has {route_count} routes registered (sync serverless default)", flush=True)

    # 4. Auth module validation
    from backend.auth import CredentialsPayload, _normalize_email
    try:
        _normalize_email("bad")
        assert False, "Should have raised"
    except ValueError:
        pass
    assert _normalize_email("  TEST@Example.COM  ") == "test@example.com"
    print("PASS: email validation", flush=True)

    # 5. Config helpers
    from backend.config import is_supabase_configured, require_supabase_public
    assert is_supabase_configured()
    url, key = require_supabase_public()
    assert url == "https://example.supabase.co"
    assert key == "sb_publishable_test"
    print("PASS: config helpers", flush=True)

    # 6. Supabase client builds correct headers
    from backend.supabase_client import _auth_headers
    h = _auth_headers("mykey", "mytoken")
    assert h["apikey"] == "mykey"
    assert h["Authorization"] == "Bearer mytoken"
    assert h["Content-Type"] == "application/json"
    print("PASS: auth headers", flush=True)

    # 7. Sheet upload sniffs image types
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

    # 8. Documents payload validation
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

    # 9. Processing V3 7-page glyph box computation & template PDF
    from backend.processing import _v2_glyph_boxes
    boxes = _v2_glyph_boxes()
    assert set(boxes.keys()) == {1, 2, 3, 4, 5, 7}
    assert len(boxes[1]) == 19 * 10  # 19 lowercase chars * 10 variants
    assert len(boxes[7]) == 6 * 10   # P, E, I, p, e, i * 10 variants
    pdf_bytes = (ROOT / "web" / "plantilla-instawriter.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.4") and pdf_bytes.rstrip().endswith(b"%%EOF")
    print("PASS: V3 7-page glyph box layout & template PDF", flush=True)

    # 10. Health endpoint returns not_configured when env cleared
    os.environ.pop("SUPABASE_URL", None)
    os.environ.pop("SUPABASE_PUBLISHABLE_KEY", None)
    from backend.config import is_supabase_configured as isc
    assert not isc()
    print("PASS: health not_configured", flush=True)

    # 11. Global scaling preserves natural glyph proportions instead of stretching each glyph
    from backend.pdf_engine import DocumentOptions, VectorHandwritingWriter
    sample_records = [
        {
            "id": "a1",
            "tipo": "caracter",
            "texto": "a",
            "habilitada": True,
            "paths_original": [[[0, 0], [20, 0], [20, 20], [0, 20]]],
        },
        {
            "id": "p1",
            "tipo": "caracter",
            "texto": "p",
            "habilitada": True,
            "paths_original": [[[0, 0], [20, 0], [20, 36], [0, 36]]],
        },
        {
            "id": "c1",
            "tipo": "caracter",
            "texto": ",",
            "habilitada": True,
            "paths_original": [[[0, 0], [4, 0], [4, 6], [0, 6]]],
        },
    ]
    writer = VectorHandwritingWriter(None, sample_records, DocumentOptions(size_pt=15.0))
    bit_a = writer.word("a")[0]
    bit_p = writer.word("p")[0]
    bit_c = writer.word(",")[0]
    assert abs(bit_a[3] - bit_p[3]) < 1e-6 and abs(bit_a[3] - bit_c[3]) < 1e-6
    assert abs(bit_c[4] - 4 * bit_a[3]) < 1e-6  # comma keeps its 4px width, not blown up
    print("PASS: global scaling preserves glyph proportions", flush=True)

    print("\n=== ALL 11 BACKEND TESTS PASSED ===", flush=True)


if __name__ == "__main__":
    run_tests()
