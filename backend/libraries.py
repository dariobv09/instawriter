"""Handwriting library routes scoped to the authenticated owner via RLS."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user

router = APIRouter(prefix="/api/libraries", tags=["libraries"])


class CreateLibraryPayload(BaseModel):
    name: str = Field(default="Mi letra", min_length=1, max_length=100)


class RenameLibraryPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def validate_uuid(value: str, label: str = "identificador") -> str:
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{label} no válido.") from exc


async def require_owned_library(library_id: str, user: AuthenticatedUser) -> dict:
    lib_id = validate_uuid(library_id, "library_id")
    rows = await sb.rest_request(
        "GET",
        "handwriting_libraries",
        user_token=user.access_token,
        params={
            "select": "id,user_id,name,status,storage_path,created_at",
            "id": f"eq.{lib_id}",
        },
    )
    if not rows or rows[0].get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Biblioteca no encontrada.")
    return rows[0]


@router.get("")
async def list_libraries(user: AuthenticatedUser = Depends(get_current_user)):
    rows = await sb.rest_request(
        "GET",
        "handwriting_libraries",
        user_token=user.access_token,
        params={
            "select": "id,name,status,storage_path,created_at",
            "order": "created_at.desc",
        },
    )
    return {"libraries": rows or []}


@router.post("", status_code=201)
async def create_library(
    payload: CreateLibraryPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="El nombre no puede estar vacío.")
    rows = await sb.rest_request(
        "POST",
        "handwriting_libraries",
        user_token=user.access_token,
        json_body={"name": name},
        prefer="return=representation",
    )
    return {"library": rows[0] if rows else None}


@router.patch("/{library_id}")
async def rename_library(
    library_id: str,
    payload: RenameLibraryPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="El nombre no puede estar vacío.")
    rows = await sb.rest_request(
        "PATCH",
        "handwriting_libraries",
        user_token=user.access_token,
        params={"id": f"eq.{lib['id']}"},
        json_body={"name": name},
        prefer="return=representation",
    )
    return {"library": rows[0] if rows else lib}


@router.get("/{library_id}")
async def get_library_detail(
    library_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    sheets = await sb.rest_request(
        "GET",
        "sample_sheets",
        user_token=user.access_token,
        params={
            "select": "id,sheet_number,storage_path,status,review_notes,created_at",
            "library_id": f"eq.{lib['id']}",
            "order": "sheet_number.asc",
        },
    )
    jobs = await sb.rest_request(
        "GET",
        "processing_jobs",
        user_token=user.access_token,
        params={
            "select": "id,status,progress,attempts,error_code,created_at,completed_at",
            "library_id": f"eq.{lib['id']}",
            "order": "created_at.desc",
            "limit": "5",
        },
    )
    samples = await sb.rest_request(
        "GET",
        "glyph_samples",
        user_token=user.access_token,
        params={
            "select": "quality_status",
            "library_id": f"eq.{lib['id']}",
        },
    )
    counts = {"accepted": 0, "needs_review": 0, "excluded": 0}
    for row in samples or []:
        st = row.get("quality_status")
        if st in counts:
            counts[st] += 1
    from backend.sheets import load_model_profile

    model_profile = await load_model_profile(user.id, lib["id"])
    return {
        "library": lib,
        "sheets": sheets or [],
        "jobs": jobs or [],
        "sample_summary": {"total": sum(counts.values()), **counts},
        "model_profile": model_profile,
    }


@router.get("/{library_id}/samples")
async def list_library_samples(
    library_id: str,
    quality_status: str | None = Query(default=None),
    text: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    params = {
        "select": "id,sheet_id,text,variant,vector_path,metrics,quality_status",
        "library_id": f"eq.{lib['id']}",
        "order": "text.asc,variant.asc",
    }
    if quality_status:
        if quality_status not in ("accepted", "excluded", "needs_review"):
            raise HTTPException(status_code=400, detail="quality_status no válido.")
        params["quality_status"] = f"eq.{quality_status}"
    if text is not None:
        params["text"] = f"eq.{text}"
    rows = await sb.rest_request("GET", "glyph_samples", user_token=user.access_token, params=params)
    return {"samples": rows or []}
