"""Opt-in local demo routes (active only when INSTAWRITER_LOCAL_DEMO=1)."""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from backend.documents import GenerateDocumentPayload
from backend.fixes import (
    ReportFixPayload,
    analyze_fix_with_ai,
    apply_fix_to_records,
    find_matching_boxes,
)
from base_letra.probar_base import render, render_preview_png

router = APIRouter(tags=["local-demo"])

DEMO_USER_ID = "00000000-0000-0000-0000-000000000099"
DEMO_LIBRARY_ID = "00000000-0000-0000-0000-000000000001"
DEMO_BANK_PATH = Path(__file__).resolve().parent.parent / "output" / "local_demo" / "biblioteca_dario.json"

_records: list[dict] | None = None
_docs: dict[str, dict] = {}


def _get_records() -> list[dict]:
    global _records
    if _records is None:
        if not DEMO_BANK_PATH.exists():
            raise HTTPException(status_code=500, detail="No se encontró biblioteca_dario.json para el modo local.")
        _records = json.loads(DEMO_BANK_PATH.read_text(encoding="utf-8"))
    return _records


@router.get("/api/auth/me")
async def demo_me():
    return {
        "authenticated": True,
        "user": {"id": DEMO_USER_ID, "email": "local@instawriter.dev", "email_confirmed": True},
        "profile": {"id": DEMO_USER_ID, "policy_accepted_at": "2026-01-01T00:00:00Z", "policy_version": "local"},
    }


@router.get("/api/libraries")
async def demo_libraries():
    return {
        "libraries": [
            {
                "id": DEMO_LIBRARY_ID,
                "name": "Mi letra (Local)",
                "status": "ready",
                "storage_path": str(DEMO_BANK_PATH),
                "created_at": "2026-01-01T00:00:00Z",
            }
        ]
    }


@router.get("/api/documents")
async def demo_list_documents():
    items = [
        {
            "id": d["id"],
            "library_id": d["library_id"],
            "title": d["title"],
            "settings_json": d["settings_json"],
            "status": "ready",
            "page_count": d["page_count"],
            "created_at": d["created_at"],
        }
        for d in reversed(list(_docs.values()))
    ]
    return {"documents": items}


@router.post("/api/documents/generate")
async def demo_generate_document(payload: GenerateDocumentPayload):
    records = _get_records()
    settings = payload.model_dump(exclude={"library_id", "text", "return_pdf", "title"})
    output = io.BytesIO()
    try:
        pages, boxes = await run_in_threadpool(
            render, records, payload.text, output, title=payload.title, collect_boxes=True, **settings
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    pdf = output.getvalue()
    if payload.return_pdf:
        return Response(pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})

    did = str(uuid4())
    doc = {
        "id": did,
        "library_id": DEMO_LIBRARY_ID,
        "title": payload.title,
        "text_content": payload.text,
        "settings_json": settings,
        "status": "ready",
        "page_count": pages,
        "pdf_bytes": pdf,
        "boxes": boxes,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _docs[did] = doc
    route = f"/api/documents/{did}/download"
    return {
        "document": {k: v for k, v in doc.items() if k not in {"pdf_bytes", "boxes", "text_content"}},
        "page_count": pages,
        "download_url": route + "?direct=1",
        "preview_url": route + "?direct=1&inline=1",
        "preview_image_url": f"/api/documents/{did}/preview-image?page=1",
    }


@router.get("/api/documents/{document_id}/download")
async def demo_download_document(
    document_id: str,
    direct: bool = Query(default=False),
    inline: bool = Query(default=False),
):
    doc = _docs.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    if direct:
        disp = "inline" if inline else "attachment"
        return Response(
            content=doc["pdf_bytes"],
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'{disp}; filename="instawriter-{document_id[:8]}.pdf"',
                "Cache-Control": "no-store",
            },
        )
    return {"url": f"/api/documents/{document_id}/download?direct=1", "expires_in": 300}


@router.get("/api/documents/{document_id}/preview-image")
async def demo_preview_image(document_id: str, page: int = Query(default=1, ge=1, le=200)):
    doc = _docs.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    if doc.get("page_count") and page > doc["page_count"]:
        raise HTTPException(status_code=404, detail="Página no encontrada.")
    records = _get_records()
    png_bytes = await run_in_threadpool(
        render_preview_png, records, doc["text_content"], page_num=page, **doc["settings_json"]
    )
    return Response(content=png_bytes, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/api/documents/{document_id}/fix")
async def demo_fix_document(document_id: str, payload: ReportFixPayload):
    doc = _docs.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    records = _get_records()
    candidates = find_matching_boxes(doc["boxes"], payload.page, payload.bbox)
    decision = await analyze_fix_with_ai(payload.comment.strip(), candidates, payload.crop_data_url)
    changed, message = apply_fix_to_records(records, decision)

    page_count = doc["page_count"]
    if changed:
        output = io.BytesIO()
        page_count, new_boxes = await run_in_threadpool(
            render,
            records,
            doc["text_content"],
            output,
            title=doc["title"],
            collect_boxes=True,
            **doc["settings_json"],
        )
        doc["pdf_bytes"] = output.getvalue()
        doc["boxes"] = new_boxes
        doc["page_count"] = page_count

    route = f"/api/documents/{document_id}/download"
    v = uuid4().hex[:8]
    return {
        "fixed": changed,
        "action": decision["action"],
        "message": message,
        "page_count": page_count,
        "preview_url": f"{route}?direct=1&inline=1&v={v}",
        "preview_image_url": f"/api/documents/{document_id}/preview-image?page=1&v={v}",
        "download_url": f"{route}?direct=1",
    }
