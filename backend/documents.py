"""Document generation routes: validates text/options, invokes PDF engine, stores private PDFs."""
import io
import json
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.config import MAX_SHEET_BYTES, MAX_TEXT_CHARS
from backend.libraries import require_owned_library, validate_uuid
from backend.notebook_analyzer import analyze_notebook_page
from backend.sheets import sniff_image_type, validate_image_dimensions
from base_letra.probar_base import render, render_preview_png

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
    spacing_mm: float = Field(default=10, ge=2, le=25)
    word_spacing_factor: float = Field(default=1.0, ge=0.5, le=2.5)
    letter_spacing_factor: float = Field(default=1.0, ge=0.5, le=2.5)
    margins_odd: MarginsPayload = Field(
        default_factory=lambda: MarginsPayload(top=22, bottom=10, left=25, right=10)
    )
    margins_even: MarginsPayload = Field(
        default_factory=lambda: MarginsPayload(top=22, bottom=10, left=10, right=25)
    )
    seed: int = Field(default=26, ge=0, le=999_999)
    return_pdf: bool = False


@router.post("/generate")
async def generate_document(
    payload: GenerateDocumentPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(payload.library_id, user)
    bank_path = lib.get("storage_path") or ""
    if lib["status"] != "ready" or not bank_path.startswith(f"{user.id}/{lib['id']}/ink-v1/bank-"):
        raise HTTPException(409, "Procesa las cinco fichas de la plantilla actual antes de generar.")
    records = json.loads(await sb.storage_download("libraries", bank_path))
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
        return Response(pdf,media_type="application/pdf",headers={"Cache-Control":"no-store"})
    did = str(uuid4())
    path = f"{user.id}/{lib['id']}/{did}.pdf"
    boxes_path = f"{user.id}/{lib['id']}/doc-boxes/{did}.json"
    await sb.storage_upload("documents",path,pdf,"application/pdf",upsert=False)
    await sb.storage_upload(
        "libraries",
        boxes_path,
        json.dumps(boxes, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )
    rows = await sb.rest_request("POST","documents",use_service_role=True,prefer="return=representation",
                                 json_body={"id":did,"user_id":user.id,"library_id":lib["id"],
                                            "title":payload.title,"text_content":payload.text,
                                            "settings_json":settings,"status":"ready",
                                            "pdf_path":path,"page_count":pages})
    route = f"/api/documents/{did}/download"
    return {"document":rows[0],"page_count":pages,"download_url":route+"?direct=1",
            "preview_url":route+"?direct=1&inline=1",
            "preview_image_url":f"/api/documents/{did}/preview-image?page=1"}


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
    inline: bool = Query(default=False),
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
                "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="instawriter-{did[:8]}.pdf"',
                "Cache-Control": "no-store",
            },
        )

    url = await sb.storage_create_signed_url("documents", doc["pdf_path"], expires_in=300)
    return {"url": url, "expires_in": 300}


@router.get("/{document_id}/preview-image")
async def preview_document_image(
    document_id: str,
    page: int = Query(default=1, ge=1, le=200),
    user: AuthenticatedUser = Depends(get_current_user),
):
    did = validate_uuid(document_id, "document_id")
    rows = await sb.rest_request(
        "GET",
        "documents",
        user_token=user.access_token,
        params={
            "select": "id,user_id,library_id,text_content,settings_json,status,page_count",
            "id": f"eq.{did}",
        },
    )
    if not rows or rows[0].get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    doc = rows[0]
    if doc.get("status") != "ready":
        raise HTTPException(status_code=409, detail="El documento aún no está listo.")
    if doc.get("page_count") and page > doc["page_count"]:
        raise HTTPException(status_code=404, detail="Página no encontrada.")
    lib = await require_owned_library(doc["library_id"], user)
    bank_path = lib.get("storage_path") or ""
    if not bank_path:
        raise HTTPException(status_code=409, detail="Biblioteca no disponible.")
    records = json.loads(await sb.storage_download("libraries", bank_path))
    settings = doc.get("settings_json") or {}
    png_bytes = await run_in_threadpool(
        render_preview_png, records, doc["text_content"], page_num=page, **settings
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/analyze-notebook")
async def analyze_notebook(
    side: Literal["odd", "even"] = Form(...),
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    data = await file.read(MAX_SHEET_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="La imagen está vacía.")
    if len(data) > MAX_SHEET_BYTES:
        raise HTTPException(status_code=413, detail="La foto supera el límite de 15 MB.")
    sniff_image_type(data)
    await run_in_threadpool(validate_image_dimensions, data)
    return await run_in_threadpool(analyze_notebook_page, data, side)
