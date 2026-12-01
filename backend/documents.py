"""Document generation routes: validates text/options, invokes PDF engine, stores private PDFs."""
import json
from typing import Any, Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.config import MAX_TEXT_CHARS
from backend.libraries import require_owned_library, validate_uuid
from backend.pdf_engine import (
    DocumentOptions,
    MarginSettings,
    MissingGlyphError,
    render_handwriting_pdf,
)

router = APIRouter(prefix="/api/documents", tags=["documents"])


class MarginsPayload(BaseModel):
    top: float = Field(default=22, ge=5, le=60)
    bottom: float = Field(default=10, ge=5, le=60)
    left: float = Field(default=25, ge=5, le=60)
    right: float = Field(default=10, ge=5, le=60)


class GenerateDocumentPayload(BaseModel):
    library_id: str
    title: str = Field(default="Documento", min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    size_pt: float = Field(default=15, ge=10, le=20)
    ink: Literal["black", "blue"] = "black"
    spacing_mm: float = Field(default=10, ge=4, le=25)
    word_spacing_factor: float = Field(default=1.0, ge=0.5, le=2.5)
    letter_spacing_factor: float = Field(default=1.0, ge=0.5, le=2.5)
    margins_odd: MarginsPayload = Field(
        default_factory=lambda: MarginsPayload(top=22, bottom=10, left=25, right=10)
    )
    margins_even: MarginsPayload = Field(
        default_factory=lambda: MarginsPayload(top=22, bottom=10, left=10, right=25)
    )
    seed: int = Field(default=24, ge=0, le=999_999)
    return_pdf: bool = False


@router.post("/generate")
async def generate_document(
    payload: GenerateDocumentPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    text_clean = payload.text.strip()
    if not text_clean:
        raise HTTPException(status_code=422, detail="El texto no puede estar vacío.")

    lib = await require_owned_library(payload.library_id, user)
    if lib.get("status") != "ready" or not lib.get("storage_path"):
        raise HTTPException(
            status_code=409,
            detail="La biblioteca todavía no está lista. Procesa y revisa tus fichas primero.",
        )

    raw_lib = await sb.storage_download("libraries", lib["storage_path"])
    try:
        records = json.loads(raw_lib.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail="No se pudo leer la biblioteca vectorial.") from exc

    doc_id = str(uuid4())
    settings_json: dict[str, Any] = {
        "size_pt": payload.size_pt,
        "ink": payload.ink,
        "spacing_mm": payload.spacing_mm,
        "word_spacing_factor": payload.word_spacing_factor,
        "letter_spacing_factor": payload.letter_spacing_factor,
        "margins_odd": payload.margins_odd.model_dump(),
        "margins_even": payload.margins_even.model_dump(),
        "seed": payload.seed,
    }
    await sb.rest_request(
        "POST",
        "documents",
        use_service_role=True,
        json_body={
            "id": doc_id,
            "user_id": user.id,
            "library_id": lib["id"],
            "title": payload.title.strip(),
            "text_content": text_clean,
            "settings_json": settings_json,
            "status": "processing",
        },
    )

    options = DocumentOptions(
        size_pt=payload.size_pt,
        ink=payload.ink,
        spacing_mm=float(payload.spacing_mm),
        margins_odd=MarginSettings(**payload.margins_odd.model_dump()),
        margins_even=MarginSettings(**payload.margins_even.model_dump()),
        seed=payload.seed,
        word_spacing_factor=payload.word_spacing_factor,
        letter_spacing_factor=payload.letter_spacing_factor,
    )
    try:
        pdf_bytes, page_count = render_handwriting_pdf(
            records,
            text_clean,
            options,
            title=payload.title.strip(),
        )
    except MissingGlyphError as exc:
        await sb.rest_request(
            "PATCH",
            "documents",
            use_service_role=True,
            params={"id": f"eq.{doc_id}"},
            json_body={"status": "failed", "error_code": "missing_glyphs"},
        )
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "missing_chars": exc.missing_chars},
        ) from exc
    except RuntimeError as exc:
        await sb.rest_request(
            "PATCH",
            "documents",
            use_service_role=True,
            params={"id": f"eq.{doc_id}"},
            json_body={"status": "failed", "error_code": str(exc)[:100]},
        )
        raise HTTPException(status_code=503, detail="Motor PDF no disponible en este entorno.") from exc

    pdf_path = f"{user.id}/{lib['id']}/{doc_id}.pdf"
    await sb.storage_upload("documents", pdf_path, pdf_bytes, "application/pdf", upsert=True)
    rows = await sb.rest_request(
        "PATCH",
        "documents",
        use_service_role=True,
        params={"id": f"eq.{doc_id}", "user_id": f"eq.{user.id}"},
        json_body={"status": "ready", "pdf_path": pdf_path, "page_count": page_count},
        prefer="return=representation",
    )
    doc = rows[0] if rows else {"id": doc_id, "page_count": page_count, "pdf_path": pdf_path}
    if payload.return_pdf:
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="instawriter-{doc_id[:8]}.pdf"',
                "Cache-Control": "no-store",
            },
        )

    download_url = await sb.storage_create_signed_url("documents", pdf_path, expires_in=300)
    return {
        "document": doc,
        "page_count": page_count,
        "download_url": download_url,
        "expires_in": 300,
    }


@router.get("")
async def list_documents(user: AuthenticatedUser = Depends(get_current_user)):
    rows = await sb.rest_request(
        "GET",
        "documents",
        user_token=user.access_token,
        params={
            "select": "id,library_id,title,settings_json,status,page_count,error_code,created_at",
            "order": "created_at.desc",
            "limit": "50",
        },
    )
    return {"documents": rows or []}


@router.get("/{document_id}/download")
async def download_document(
    document_id: str,
    direct: bool = Query(default=False),
    user: AuthenticatedUser = Depends(get_current_user),
):
    did = validate_uuid(document_id, "document_id")
    rows = await sb.rest_request(
        "GET",
        "documents",
        user_token=user.access_token,
        params={
            "select": "id,user_id,title,status,pdf_path",
            "id": f"eq.{did}",
        },
    )
    if not rows or rows[0].get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    doc = rows[0]
    if doc.get("status") != "ready" or not doc.get("pdf_path"):
        raise HTTPException(status_code=409, detail="El documento aún no está listo.")

    if direct:
        pdf_bytes = await sb.storage_download("documents", doc["pdf_path"])
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="instawriter-{did[:8]}.pdf"',
                "Cache-Control": "no-store",
            },
        )

    url = await sb.storage_create_signed_url("documents", doc["pdf_path"], expires_in=300)
    return {"url": url, "expires_in": 300}
