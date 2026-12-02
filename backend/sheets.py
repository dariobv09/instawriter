"""Validated sample sheet uploads and signed private previews."""
import io
import json
from typing import Any, Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.config import MAX_SHEET_BYTES, MAX_SHEET_NUMBER, MIN_SHEET_NUMBER
from backend.libraries import require_owned_library
from backend.model_analyzer import analyze_a4_notebook_page

router = APIRouter(prefix="/api/libraries", tags=["sheets"])

IMAGE_SIGNATURES: tuple[tuple[str, str, bytes], ...] = (
    ("image/jpeg", "jpg", b"\xff\xd8\xff"),
    ("image/png", "png", b"\x89PNG\r\n\x1a\n"),
)


def sniff_image_type(data: bytes) -> tuple[str, str]:
    for mime, ext, sig in IMAGE_SIGNATURES:
        if data.startswith(sig):
            return mime, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    raise HTTPException(
        status_code=415,
        detail="Formato de imagen no compatible. Usa JPG, PNG o WebP.",
    )


def validate_image_dimensions(data: bytes) -> tuple[int, int] | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            width, height = im.size
    except Exception as exc:
        raise HTTPException(status_code=400, detail="La imagen está dañada o no se puede leer.") from exc
    if width*height > 40_000_000:
        raise HTTPException(422, "La foto tiene demasiados píxeles. Envíala a menor resolución.")
    if width < 300 or height < 300:
        raise HTTPException(
            status_code=400,
            detail="La resolución de la foto es demasiado baja. Haz una foto más nítida de la hoja completa.",
        )
    return width, height


@router.post("/{library_id}/sheets", status_code=201)
async def upload_sheet(
    library_id: str,
    sheet_number: int = Form(..., ge=MIN_SHEET_NUMBER, le=MAX_SHEET_NUMBER),
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    active_jobs = await sb.rest_request(
        "GET",
        "processing_jobs",
        user_token=user.access_token,
        params={
            "select": "id,status",
            "library_id": f"eq.{lib['id']}",
            "status": "in.(queued,processing)",
            "limit": "1",
        },
    )
    if active_jobs:
        raise HTTPException(
            status_code=409,
            detail="Hay un procesamiento en curso para esta biblioteca. Espera a que termine antes de sustituir fichas.",
        )

    raw = await file.read(MAX_SHEET_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    if len(raw) > MAX_SHEET_BYTES:
        raise HTTPException(status_code=413, detail="Cada ficha debe pesar como máximo 15 MB.")

    mime, ext = sniff_image_type(raw)
    dims = validate_image_dimensions(raw)
    storage_path = f"{user.id}/{lib['id']}/sheet-{sheet_number}-{uuid4().hex}.{ext}"

    await sb.storage_upload("samples", storage_path, raw, mime, upsert=True)
    rows = await sb.rest_request(
        "POST",
        "sample_sheets",
        use_service_role=True,
        params={"on_conflict": "library_id,sheet_number"},
        json_body={
            "user_id": user.id,
            "library_id": lib["id"],
            "sheet_number": sheet_number,
            "storage_path": storage_path,
            "status": "uploaded",
            "review_notes": None,
        },
        prefer="return=representation,resolution=merge-duplicates",
    )
    return {
        "sheet": rows[0] if rows else None,
        "dimensions": {"width": dims[0], "height": dims[1]} if dims else None,
    }


@router.get("/{library_id}/sheets/{sheet_number}/preview-url")
async def get_sheet_preview_url(
    library_id: str,
    sheet_number: int,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not (MIN_SHEET_NUMBER <= sheet_number <= MAX_SHEET_NUMBER):
        raise HTTPException(status_code=400, detail="Número de ficha no válido.")
    lib = await require_owned_library(library_id, user)
    sheets = await sb.rest_request(
        "GET",
        "sample_sheets",
        user_token=user.access_token,
        params={
            "select": "id,storage_path",
            "library_id": f"eq.{lib['id']}",
            "sheet_number": f"eq.{sheet_number}",
            "limit": "1",
        },
    )
    if not sheets:
        raise HTTPException(status_code=404, detail="Ficha no encontrada.")
    signed_url = await sb.storage_create_signed_url("samples", sheets[0]["storage_path"], expires_in=300)
    return {"url": signed_url, "expires_in": 300}


def _model_profile_path(user_id: str, library_id: str) -> str:
    return f"{user_id}/{library_id}/notebook_profile.json"


async def load_model_profile(user_id: str, library_id: str) -> dict[str, Any] | None:
    try:
        raw = await sb.storage_download("libraries", _model_profile_path(user_id, library_id))
        return json.loads(raw.decode("utf-8"))
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise
    except Exception:
        return None


def _mirror_margins(m: dict[str, float]) -> dict[str, float]:
    return {
        "top": m["top"],
        "bottom": m["bottom"],
        "left": m["right"],
        "right": m["left"],
    }


def _combine_model_profile(profile: dict[str, Any]) -> dict[str, Any]:
    odd = profile.get("odd")
    even = profile.get("even")
    sides = [s for s in (odd, even) if isinstance(s, dict)]
    if not sides:
        return profile
    margins_odd = odd["margins"] if odd else _mirror_margins(even["margins"])
    margins_even = even["margins"] if even else _mirror_margins(odd["margins"])
    spacing = round(sum(s["spacing_mm"] for s in sides) / len(sides) * 2.0) / 2.0
    size_pt = round(sum(s["size_pt"] for s in sides) / len(sides), 1)
    word_factor = round(sum(s["word_spacing_factor"] for s in sides) / len(sides), 2)
    letter_factor = round(sum(s["letter_spacing_factor"] for s in sides) / len(sides), 2)
    profile["combined"] = {
        "margins_odd": margins_odd,
        "margins_even": margins_even,
        "spacing_mm": spacing,
        "size_pt": size_pt,
        "word_spacing_factor": word_factor,
        "letter_spacing_factor": letter_factor,
    }
    return profile


@router.get("/{library_id}/model-sheets")
async def get_model_sheets(
    library_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    profile = await load_model_profile(user.id, lib["id"])
    return {"model_profile": profile}


@router.post("/{library_id}/model-sheets", status_code=201)
async def upload_model_sheet(
    library_id: str,
    side: Literal["odd", "even"] = Form(...),
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    raw = await file.read(MAX_SHEET_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="El archivo de la carilla está vacío.")
    if len(raw) > MAX_SHEET_BYTES:
        raise HTTPException(status_code=413, detail="Cada carilla debe pesar como máximo 15 MB.")

    mime, ext = sniff_image_type(raw)
    validate_image_dimensions(raw)
    analysis = await run_in_threadpool(analyze_a4_notebook_page, raw, allow_crop=True)

    img_path = f"{user.id}/{lib['id']}/model-{side}-{uuid4().hex}.{ext}"
    await sb.storage_upload("samples", img_path, raw, mime, upsert=True)
    analysis["storage_path"] = img_path

    profile = await load_model_profile(user.id, lib["id"]) or {}
    profile[side] = analysis
    _combine_model_profile(profile)

    await sb.storage_upload(
        "libraries",
        _model_profile_path(user.id, lib["id"]),
        json.dumps(profile, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )
    return {"side": side, "analysis": analysis, "model_profile": profile}
