"""AI-assisted handwriting defect reporting and automatic library repair."""
import io
import json
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.config import get_openai_api_key
from backend.libraries import require_owned_library, validate_uuid
from base_letra.probar_base import render

router = APIRouter(prefix="/api/documents", tags=["fixes"])


class BBoxPayload(BaseModel):
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)


class ReportFixPayload(BaseModel):
    page: int = Field(ge=1, le=200)
    bbox: BBoxPayload
    comment: str = Field(min_length=2, max_length=500)
    crop_data_url: str | None = Field(default=None, max_length=2_000_000)


def find_matching_boxes(boxes: list[dict], page: int, bbox: BBoxPayload) -> list[dict]:
    """Return glyph boxes on `page` intersecting `bbox`, ordered by overlap and proximity."""
    x0, x1 = min(bbox.x0, bbox.x1), max(bbox.x0, bbox.x1)
    y0, y1 = min(bbox.y0, bbox.y1), max(bbox.y0, bbox.y1)
    pad = 0.012
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0

    hits = []
    for box in boxes:
        if box.get("page") != page:
            continue
        bx0, by0, bx1, by1 = box["x0"], box["y0"], box["x1"], box["y1"]
        ix0 = max(x0 - pad, bx0)
        iy0 = max(y0 - pad, by0)
        ix1 = min(x1 + pad, bx1)
        iy1 = min(y1 + pad, by1)
        if ix1 > ix0 and iy1 > iy0:
            area = (ix1 - ix0) * (iy1 - iy0)
            bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
            dist = ((bcx - cx) ** 2 + (bcy - cy) ** 2) ** 0.5
            hits.append((area, -dist, box))

    hits.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in hits]


def _heuristic_decision(comment: str, candidates: list[dict]) -> dict:
    """Fallback deterministic decision when OpenAI is unavailable or returns invalid output."""
    text = comment.lower()
    target = candidates[0] if candidates else None
    if not target:
        return {
            "action": "log_only",
            "target_record_id": None,
            "scale_multiplier": 1.0,
            "reason": "No se localizó ningún glifo en esa zona; se registró el aviso para revisión.",
        }

    if any(w in text for w in ("pequeñ", "chiquit", "diminut", "enana", "baja")):
        return {
            "action": "rescale_variant",
            "target_record_id": target["record_id"],
            "scale_multiplier": 1.28,
            "reason": f"Se aumentó el tamaño de la variante '{target['texto']}' en tu biblioteca.",
        }
    if any(w in text for w in ("grand", "enorm", "gigant", "alta")):
        return {
            "action": "rescale_variant",
            "target_record_id": target["record_id"],
            "scale_multiplier": 0.8,
            "reason": f"Se redujo el tamaño de la variante '{target['texto']}' en tu biblioteca.",
        }
    return {
        "action": "disable_variant",
        "target_record_id": target["record_id"],
        "scale_multiplier": 1.0,
        "reason": f"Se desactivó la variante defectuosa de '{target['texto']}' en tu biblioteca.",
    }


async def analyze_fix_with_ai(
    comment: str,
    candidates: list[dict],
    crop_data_url: str | None,
) -> dict:
    """Ask OpenAI Vision/LLM to choose the exact repair action on the user's glyph bank."""
    api_key = get_openai_api_key()
    if not api_key or not candidates:
        return _heuristic_decision(comment, candidates)

    compact_candidates = [
        {
            "record_id": c["record_id"],
            "texto": c["texto"],
            "tipo": c["tipo"],
            "scale": c["scale"],
        }
        for c in candidates[:8]
    ]
    prompt = (
        "Eres el motor de reparación caligráfica de InstaWriter. El usuario rodeó un fallo en su documento "
        "y escribió un comentario.\n"
        f"Comentario del usuario: {comment!r}\n"
        f"Glifos candidatos dentro del círculo: {json.dumps(compact_candidates, ensure_ascii=False)}\n\n"
        "Elige UNA acción en JSON estricto con las claves:\n"
        '- "action": "disable_variant" | "rescale_variant" | "disable_union" | "log_only"\n'
        '- "target_record_id": uno de los record_id candidatos (o null si log_only)\n'
        '- "scale_multiplier": número entre 0.65 y 1.55 (solo relevante para rescale_variant; 1.0 en otro caso)\n'
        '- "reason": explicación breve en español (máx 140 caracteres) de lo que se corrigió.'
    )

    content: list[dict] = [{"type": "text", "text": prompt}]
    if crop_data_url and crop_data_url.startswith("data:image/png;base64,"):
        content.append({"type": "image_url", "image_url": {"url": crop_data_url}})

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "messages": [{"role": "user", "content": content}],
                },
            )
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(raw)
            valid_ids = {c["record_id"] for c in compact_candidates}
            action = parsed.get("action")
            target_id = parsed.get("target_record_id")
            if action not in {"disable_variant", "rescale_variant", "disable_union", "log_only"}:
                return _heuristic_decision(comment, candidates)
            if action != "log_only" and target_id not in valid_ids:
                target_id = compact_candidates[0]["record_id"]
            mult = float(parsed.get("scale_multiplier", 1.0))
            mult = max(0.65, min(1.55, mult))
            reason = str(parsed.get("reason") or "Corrección aplicada en tu biblioteca.")[:180]
            return {
                "action": action,
                "target_record_id": target_id,
                "scale_multiplier": mult,
                "reason": reason,
            }
    except Exception:
        return _heuristic_decision(comment, candidates)


def apply_fix_to_records(records: list[dict], decision: dict) -> tuple[bool, str]:
    """Mutate `records` in-place according to `decision`. Returns (changed, final_message)."""
    action: Literal["disable_variant", "rescale_variant", "disable_union", "log_only"] = decision["action"]
    target_id = decision.get("target_record_id")
    if action == "log_only" or target_id is None:
        return False, decision.get("reason", "Fallo registrado en tu biblioteca.")

    target = next((r for r in records if r.get("id") == target_id), None)
    if not target:
        return False, "No se encontró esa variante en tu biblioteca."

    same_label_enabled = [
        r for r in records
        if r.get("tipo") == target.get("tipo")
        and r.get("texto") == target.get("texto")
        and r.get("habilitada")
        and r.get("id") != target_id
    ]

    if action in {"disable_variant", "disable_union"}:
        if not same_label_enabled and target.get("tipo") == "caracter":
            return False, (
                f"Es tu única muestra activa de '{target['texto']}'. "
                "Se registró el fallo; conviene revisar esa letra en tus fichas."
            )
        target["habilitada"] = False
        return True, decision.get("reason") or f"Variante de '{target['texto']}' desactivada."

    if action == "rescale_variant":
        prev_fix = float(target.get("scale_fix", 1.0))
        new_fix = max(0.55, min(1.85, round(prev_fix * float(decision["scale_multiplier"]), 4)))
        target["scale_fix"] = new_fix
        return True, decision.get("reason") or f"Tamaño de '{target['texto']}' ajustado."

    return False, decision.get("reason", "Reporte guardado.")


@router.post("/{document_id}/fix")
async def report_and_fix_document(
    document_id: str,
    payload: ReportFixPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    did = validate_uuid(document_id, "document_id")
    rows = await sb.rest_request(
        "GET",
        "documents",
        user_token=user.access_token,
        params={
            "select": "id,user_id,library_id,title,text_content,settings_json,status,pdf_path",
            "id": f"eq.{did}",
        },
    )
    if not rows or rows[0].get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    doc = rows[0]
    lib = await require_owned_library(doc["library_id"], user)
    bank_path = lib.get("storage_path") or ""
    if lib["status"] != "ready" or not bank_path.startswith(f"{user.id}/{lib['id']}/ink-v1/bank-"):
        raise HTTPException(status_code=409, detail="La biblioteca de este documento no está lista.")

    records = json.loads(await sb.storage_download("libraries", bank_path))
    boxes_path = f"{user.id}/{lib['id']}/doc-boxes/{did}.json"
    try:
        boxes = json.loads(await sb.storage_download("libraries", boxes_path))
    except HTTPException:
        boxes = []

    candidates = find_matching_boxes(boxes, payload.page, payload.bbox)
    decision = await analyze_fix_with_ai(payload.comment.strip(), candidates, payload.crop_data_url)
    changed, message = apply_fix_to_records(records, decision)

    fix_log = {
        "id": str(uuid4()),
        "document_id": did,
        "page": payload.page,
        "bbox": payload.bbox.model_dump(),
        "comment": payload.comment.strip(),
        "decision": decision,
        "applied": changed,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await sb.storage_upload(
        "libraries",
        f"{user.id}/{lib['id']}/fixes/{fix_log['id']}.json",
        json.dumps(fix_log, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )

    page_count = None
    if changed:
        await sb.storage_upload(
            "libraries",
            bank_path,
            json.dumps(records, ensure_ascii=False).encode("utf-8"),
            "application/json",
            upsert=True,
        )
        settings = doc.get("settings_json") or {}
        output = io.BytesIO()
        page_count, new_boxes = await run_in_threadpool(
            render,
            records,
            doc["text_content"],
            output,
            title=doc["title"],
            collect_boxes=True,
            **settings,
        )
        await sb.storage_upload("documents", doc["pdf_path"], output.getvalue(), "application/pdf", upsert=True)
        await sb.storage_upload(
            "libraries",
            boxes_path,
            json.dumps(new_boxes, ensure_ascii=False).encode("utf-8"),
            "application/json",
            upsert=True,
        )
        await sb.rest_request(
            "PATCH",
            "documents",
            use_service_role=True,
            params={"id": f"eq.{did}"},
            json_body={"page_count": page_count},
        )

    route = f"/api/documents/{did}/download"
    v = uuid4().hex[:8]
    return {
        "fixed": changed,
        "action": decision["action"],
        "message": message,
        "page_count": page_count,
        "preview_url": f"{route}?direct=1&inline=1&v={v}",
        "preview_image_url": f"/api/documents/{did}/preview-image?page=1&v={v}",
        "download_url": f"{route}?direct=1",
    }
