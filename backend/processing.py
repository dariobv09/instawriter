"""Sample-sheet processing pipeline: alignment, segmentation, vectorization, and OpenAI review."""
import asyncio
import base64
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from typing import Any
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.config import (
    MAX_SHEET_NUMBER,
    MIN_SHEET_NUMBER,
    MIN_SHEETS_FOR_PROCESSING,
    get_openai_api_key,
)
from backend.libraries import require_owned_library, validate_uuid

router = APIRouter(prefix="/api", tags=["processing"])

# Canonical LETRA-V2 layout (in A4 mm from bottom-left, matching crear_plantilla_v2.py).
CANONICAL_W_PX = 1654  # ~200 DPI over 210 mm
CANONICAL_H_PX = 2339  # ~200 DPI over 297 mm
MM_TO_CANONICAL = CANONICAL_W_PX / 210.0
CROSS_MM = ((10.0, 10.0), (200.0, 10.0), (10.0, 287.0), (200.0, 287.0))


class ProcessRequest(BaseModel):
    run_in_background: bool = False


COORDS_PATH = Path(__file__).resolve().parent / "template_v3_coords.json"


def _top_mm_box_to_px(box_top_mm: list[float]) -> tuple[int, int, int, int]:
    """Convert top-left A4 mm [x, y_top, w, h] into top-down pixel box (x1, y1, x2, y2)."""
    x_mm, y_mm, w_mm, h_mm = box_top_mm
    return (
        round(x_mm * MM_TO_CANONICAL),
        round(y_mm * MM_TO_CANONICAL),
        round((x_mm + w_mm) * MM_TO_CANONICAL),
        round((y_mm + h_mm) * MM_TO_CANONICAL),
    )


def _v2_glyph_boxes() -> dict[int, list[tuple[str, int, tuple[int, int, int, int]]]]:
    if COORDS_PATH.exists():
        data = json.loads(COORDS_PATH.read_text(encoding="utf-8"))
        pages: dict[int, list[tuple[str, int, tuple[int, int, int, int]]]] = {}
        for item in data.get("samples", []):
            if item.get("type") != "caracter":
                continue
            pages.setdefault(int(item["page"]), []).append(
                (item["text"], int(item["variant"]), _top_mm_box_to_px(item["box_top_mm"]))
            )
        return pages
    return {}


def _solve_homography(src_pts: list[tuple[float, float]], dst_pts: list[tuple[float, float]]):
    import numpy as np

    matrix = []
    rhs = []
    for (x, y), (u, v) in zip(src_pts, dst_pts):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rhs.append(u)
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs.append(v)
    coeffs = np.linalg.solve(np.array(matrix, dtype=float), np.array(rhs, dtype=float))
    return tuple(float(c) for c in coeffs)


def _find_corner_crosses(gray_arr) -> tuple[list[tuple[float, float]], list[tuple[float, float]]] | tuple[None, None]:
    """Locate the four '+' registration crosses near the A4 sheet corners."""
    import numpy as np
    from PIL import Image

    h, w = gray_arr.shape
    ana_w = 1000
    ana_h = max(100, int(round(h * (ana_w / float(w)))))
    scale_x = w / float(ana_w)
    scale_y = h / float(ana_h)
    small = np.array(
        Image.fromarray(gray_arr.astype("uint8")).resize((ana_w, ana_h), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )

    paper_hi = float(np.percentile(small, 85))
    paper_ys, paper_xs = np.where(small > max(90.0, paper_hi * 0.65))
    if len(paper_xs) > (ana_w * ana_h * 0.20):
        px0, px1 = int(np.percentile(paper_xs, 1)), int(np.percentile(paper_xs, 99))
        py0, py1 = int(np.percentile(paper_ys, 1)), int(np.percentile(paper_ys, 99))
    else:
        px0, py0, px1, py1 = 0, 0, ana_w, ana_h

    pw = max(100, px1 - px0)
    ph = max(100, py1 - py0)
    # Crosses sit at 4.76% from left/right and 3.37% from top/bottom.
    # Search 14% x 11% windows around each corner so we stay clear of headers and letter cells.
    rx = max(36, int(pw * 0.14))
    ry = max(36, int(ph * 0.11))
    # Order: 0=bottom-left, 1=bottom-right, 2=top-left, 3=top-right.
    quadrants = [
        (max(0, px0), min(ana_w, px0 + rx), max(0, py1 - ry), min(ana_h, py1), (px0 + pw * 0.048, py1 - ph * 0.034)),
        (max(0, px1 - rx), min(ana_w, px1), max(0, py1 - ry), min(ana_h, py1), (px1 - pw * 0.048, py1 - ph * 0.034)),
        (max(0, px0), min(ana_w, px0 + rx), max(0, py0), min(ana_h, py0 + ry), (px0 + pw * 0.048, py0 + ph * 0.034)),
        (max(0, px1 - rx), min(ana_w, px1), max(0, py0), min(ana_h, py0 + ry), (px1 - pw * 0.048, py0 + ph * 0.034)),
    ]

    min_dim = max(6, int(pw * 0.008))
    max_dim = max(24, int(pw * 0.038))
    found: list[tuple[float, float] | None] = []

    for x1, x2, y1, y2, expected_ref in quadrants:
        if x2 <= x1 + 10 or y2 <= y1 + 10:
            found.append(None)
            continue
        sub_gray = small[y1:y2, x1:x2]
        local_bg = float(np.percentile(sub_gray, 85))
        dark = (local_bg - sub_gray) > max(24.0, local_bg * 0.18)
        parts = _components(dark)
        best_score = -1e9
        best_center: tuple[float, float] | None = None

        for pts in parts:
            if len(pts) < 8:
                continue
            ys, xs = zip(*pts)
            min_y, max_y = min(ys), max(ys)
            min_x, max_x = min(xs), max(xs)
            cw = max_x - min_x + 1
            ch = max_y - min_y + 1
            if cw < min_dim or ch < min_dim or cw > max_dim or ch > max_dim:
                continue
            aspect = cw / float(ch)
            if aspect < 0.60 or aspect > 1.67:
                continue
            fill_ratio = len(pts) / float(cw * ch)
            if fill_ratio < 0.05 or fill_ratio > 0.60:
                continue

            sub = dark[min_y : max_y + 1, min_x : max_x + 1]
            mid_y, mid_x = ch // 2, cw // 2
            arm_h = float(sub[max(0, mid_y - 1) : mid_y + 2, :].mean())
            arm_v = float(sub[:, max(0, mid_x - 1) : mid_x + 2].mean())
            if arm_h < 0.35 or arm_v < 0.35:
                continue
            # A '+' has mostly empty outer corner quadrants.
            qy, qx = max(1, ch // 3), max(1, cw // 3)
            corner_ink = float(
                sub[:qy, :qx].mean()
                + sub[:qy, -qx:].mean()
                + sub[-qy:, :qx].mean()
                + sub[-qy:, -qx:].mean()
            ) / 4.0
            if corner_ink > 0.25:
                continue

            cx = (min_x + max_x) * 0.5 + x1
            cy = (min_y + max_y) * 0.5 + y1
            dist_norm = ((cx - expected_ref[0]) ** 2 + (cy - expected_ref[1]) ** 2) ** 0.5 / max(1.0, pw)
            score = (arm_h + arm_v) * 2.0 - corner_ink * 2.5 - abs(1.0 - aspect) - dist_norm * 4.0
            if score > best_score:
                best_score = score
                best_center = (float(cx * scale_x), float(cy * scale_y))

        found.append(best_center)

    present = [i for i, c in enumerate(found) if c is not None]
    if len(present) == 4:
        return [c for c in found if c is not None], list(CROSS_MM)

    if len(present) == 3:
        missing = [i for i in range(4) if found[i] is None][0]
        bl, br, tl, tr = found[0], found[1], found[2], found[3]
        if missing == 0 and br and tl and tr:
            found[0] = (br[0] + tl[0] - tr[0], br[1] + tl[1] - tr[1])
        elif missing == 1 and bl and tl and tr:
            found[1] = (bl[0] + tr[0] - tl[0], bl[1] + tr[1] - tl[1])
        elif missing == 2 and bl and br and tr:
            found[2] = (bl[0] + tr[0] - br[0], bl[1] + tr[1] - br[1])
        elif missing == 3 and bl and br and tl:
            found[3] = (br[0] + tl[0] - bl[0], br[1] + tl[1] - bl[1])
        if all(c is not None for c in found):
            return [c for c in found if c is not None], list(CROSS_MM)

    return None, None


def _focus_score(gray_arr) -> float:
    import numpy as np

    g = gray_arr.astype(float)
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4.0 * g[1:-1, 1:-1]
    return float(np.var(lap))


def _normalize_sheet(raw_bytes: bytes):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw_bytes)) as opened:
        im = ImageOps.exif_transpose(opened).convert("RGB")
    gray = np.array(im.convert("L"))
    sharpness = _focus_score(gray)
    if sharpness < 18.0:
        return None, sharpness, "La foto parece desenfocada o con poca nitidez. Repítela con buena luz."

    corners, dst_mm = _find_corner_crosses(gray)
    if corners is None or dst_mm is None:
        return None, sharpness, "No se detectaron las cuatro marcas de esquina de la plantilla."

    dst_pts = [
        (x_mm * MM_TO_CANONICAL, (297.0 - y_mm) * MM_TO_CANONICAL)
        for x_mm, y_mm in dst_mm
    ]
    # PIL perspective transform maps output (dst) -> input (src).
    coeffs = _solve_homography(dst_pts, corners)
    warped = im.transform(
        (CANONICAL_W_PX, CANONICAL_H_PX),
        Image.Transform.PERSPECTIVE,
        coeffs,
        resample=Image.Resampling.BICUBIC,
    )
    return warped, sharpness, None


def _components(mask):
    import numpy as np

    visited = np.zeros(mask.shape, dtype=bool)
    out = []
    for y, x in zip(*np.where(mask)):
        if visited[y, x]:
            continue
        q = [(int(y), int(x))]
        visited[y, x] = True
        pts = []
        while q:
            yy, xx = q.pop()
            pts.append((yy, xx))
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                ny, nx = yy + dy, xx + dx
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))
        out.append(pts)
    return sorted(out, key=len, reverse=True)


def _simplify_contour(pts: list[tuple[int, int]], eps: float = 1.3):
    import numpy as np

    if len(pts) < 3:
        return pts
    a = np.asarray(pts[0])
    b = np.asarray(pts[-1])
    v = b - a
    arr = np.asarray(pts)
    norm = np.linalg.norm(v)
    dist = (
        np.linalg.norm(arr - a, axis=1)
        if norm == 0
        else np.abs(v[0] * (a[1] - arr[:, 1]) - (a[0] - arr[:, 0]) * v[1]) / norm
    )
    idx = int(np.argmax(dist))
    if dist[idx] <= eps:
        return [pts[0], pts[-1]]
    return _simplify_contour(pts[: idx + 1], eps)[:-1] + _simplify_contour(pts[idx:], eps)


def _extract_contours(mask) -> list[list[list[float]]]:
    import numpy as np

    b = np.pad(mask, 1)
    edges: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for y, x in zip(*np.where(b)):
        if not b[y - 1, x]:
            edges.setdefault((x, y), []).append((x + 1, y))
        if not b[y, x + 1]:
            edges.setdefault((x + 1, y), []).append((x + 1, y + 1))
        if not b[y + 1, x]:
            edges.setdefault((x + 1, y + 1), []).append((x, y + 1))
        if not b[y, x - 1]:
            edges.setdefault((x, y + 1), []).append((x, y))
    paths: list[list[list[float]]] = []
    while edges:
        start = next(iter(edges))
        p = start
        points: list[tuple[int, int]] = []
        direction = None
        while p in edges:
            points.append((p[0] - 1, p[1] - 1))
            options = edges[p]
            if direction is None:
                q = options[0]
            else:
                dx, dy = direction
                priority = [(-dy, dx), (dx, dy), (dy, -dx), (-dx, -dy)]
                q = min(options, key=lambda z: priority.index((z[0] - p[0], z[1] - p[1])))
            options.remove(q)
            if not options:
                del edges[p]
            direction = (q[0] - p[0], q[1] - p[1])
            p = q
            if p == start:
                break
        if p != start or len(points) < 8:
            continue
        k = len(points) // 2
        simple = _simplify_contour(points[: k + 1])[:-1] + _simplify_contour(points[k:] + [points[0]])[:-1]
        if len(simple) >= 3:
            paths.append([[round(x / 8.0, 3), round(y / 8.0, 3)] for x, y in simple])
    return paths


def _extract_glyph_from_crop(crop_rgb) -> tuple[dict[str, Any] | None, bytes | None]:
    import numpy as np
    from PIL import Image, ImageFilter

    g = np.array(crop_rgb.convert("L"), dtype=float)
    bg = float(np.percentile(g, 75))
    contrast = bg - g
    mask = contrast > max(45.0, bg * 0.29)
    raw_parts = _components(mask)
    # Filter out straight printed cell borders or horizontal guide lines.
    parts = []
    for pts in raw_parts:
        yy, xx = zip(*pts)
        pw = max(xx) - min(xx) + 1
        ph = max(yy) - min(yy) + 1
        if pw > crop_rgb.width * 0.78 and ph <= 5:
            continue
        if ph > crop_rgb.height * 0.78 and pw <= 5:
            continue
        parts.append(pts)
    if not parts:
        return None, None
    my, _ = zip(*parts[0])
    top, bottom = min(my), max(my)
    tolerance = max(13.0, (bottom - top) * 0.85)
    kept = np.zeros(mask.shape, dtype=bool)
    for pts in parts:
        if len(pts) < max(2, len(parts[0]) * 0.025):
            continue
        yy, xx = zip(*pts)
        if max(yy) < top - tolerance or min(yy) > bottom + tolerance:
            continue
        if (min(xx) < 2 or max(xx) > crop_rgb.width - 3) and len(pts) < len(parts[0]) * 0.2:
            continue
        for y, x in pts:
            kept[y, x] = True
    neighborhood = Image.fromarray((kept * 255).astype("uint8")).filter(ImageFilter.MaxFilter(3))
    alpha_arr = np.clip((contrast - 30.0) / max(45.0, bg - 65.0), 0, 1) * np.array(neighborhood) / 255.0
    alpha = Image.fromarray(np.uint8(alpha_arr * 255))
    bb = alpha.point(lambda x: 255 if x > 90 else 0).getbbox()
    if not bb:
        return None, None
    x1 = max(0, bb[0] - 3)
    y1 = max(0, bb[1] - 3)
    x2 = min(alpha.width, bb[2] + 3)
    y2 = min(alpha.height, bb[3] + 3)
    alpha = alpha.crop((x1, y1, x2, y2))

    hi = alpha.resize((alpha.width * 8, alpha.height * 8), Image.Resampling.BICUBIC).filter(
        ImageFilter.GaussianBlur(1.5)
    )
    normal = np.array(hi) > 90
    subtle = Image.blend(hi, hi.filter(ImageFilter.MinFilter(5)), 0.55)
    thin = np.array(subtle) > 105
    if not thin.any():
        subtle = Image.blend(hi, hi.filter(ImageFilter.MinFilter(3)), 0.35)
        thin = np.array(subtle) > 95
    paths = _extract_contours(thin)
    paths_original = _extract_contours(normal)
    if not paths or not paths_original:
        return None, None

    reduction = round(1.0 - float(thin.sum()) / max(1, int(normal.sum())), 4)
    buf = io.BytesIO()
    crop_rgb.crop((x1, y1, x2, y2)).save(buf, format="PNG")
    return {
        "width": alpha.width,
        "height": alpha.height,
        "paths": paths,
        "paths_original": paths_original,
        "reduccion_area": reduction,
        "ink_pixels": int((np.array(alpha) > 90).sum()),
    }, buf.getvalue()


async def _review_char_batch_with_openai(
    batch: list[tuple[str, list[tuple[int, bytes]]]],
) -> dict[str, set[int]]:
    """Review up to ~10 characters in a single compact Vision call to minimize API credits."""
    api_key = get_openai_api_key()
    if not api_key or not batch:
        return {}
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return {}

    cell_w, cell_h, pad, label_w = 84, 100, 6, 44
    max_cols = max(len(vars_) for _, vars_ in batch)
    row_h = cell_h + 20
    img_w = label_w + max_cols * (cell_w + pad) + pad
    img_h = len(batch) * row_h + pad
    grid = Image.new("RGB", (img_w, img_h), (250, 249, 246))
    draw = ImageDraw.Draw(grid)

    idx_maps: dict[str, dict[int, int]] = {}
    row_labels: list[str] = []

    for r_idx, (ch, variants) in enumerate(batch):
        y0 = pad + r_idx * row_h
        draw.text((6, y0 + cell_h // 2 - 6), f"{ch}:", fill=(20, 20, 20))
        row_labels.append(f"'{ch}'(1..{len(variants)})")
        idx_map: dict[int, int] = {}
        for pos, (rec_idx, png_bytes) in enumerate(variants, start=1):
            idx_map[pos] = rec_idx
            x0 = label_w + (pos - 1) * (cell_w + pad)
            draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + cell_h - 1], outline=(210, 210, 210))
            draw.text((x0 + 3, y0 + cell_h + 2), str(pos), fill=(60, 60, 60))
            try:
                with Image.open(io.BytesIO(png_bytes)) as im:
                    thumb = im.convert("RGB")
                    thumb.thumbnail((cell_w - 8, cell_h - 8), Image.Resampling.BILINEAR)
                    ox = x0 + (cell_w - thumb.width) // 2
                    oy = y0 + (cell_h - thumb.height) // 2
                    grid.paste(thumb, (ox, oy))
            except Exception:
                continue
        idx_maps[ch] = idx_map

    buf = io.BytesIO()
    grid.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    payload = {
        "model": "gpt-4o-mini",
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Revisor estricto de caligrafía. Responde SOLO JSON con 'results': "
                    "mapa de cada carácter a la lista de números válidos."
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Filas: " + ", ".join(row_labels) + ". "
                            "Para cada carácter incluye SOLO los números que muestren la letra o signo COMPLETO, "
                            "limpio y con correspondencia exacta (descarta cualquier muestra incompleta, cortada, "
                            "fragmentada, sin tilde en á/é/í/ó/ú/ü/ñ, sin punto en i/j, con corridas de tinta, "
                            "manchas o líneas de casilla). Si todas están mal, devuelve []. "
                            "Formato: {\"results\": {\"a\": [1, 2], ...}}"
                        ),
                    },
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "auto"}},
                ],
            },
        ],
        "max_tokens": 260,
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            res = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
        if res.status_code != 200:
            return {}
        data = json.loads(res.json()["choices"][0]["message"]["content"])
        results = data.get("results")
        if not isinstance(results, dict):
            return {}
        out: dict[str, set[int]] = {}
        for ch, idx_map in idx_maps.items():
            nums = results.get(ch)
            if isinstance(nums, list):
                out[ch] = {idx_map[int(n)] for n in nums if isinstance(n, (int, float)) and int(n) in idx_map}
        return out
    except Exception:
        return {}


async def _update_job(job_id: str, **fields: Any) -> None:
    await sb.rest_request(
        "PATCH",
        "processing_jobs",
        use_service_role=True,
        params={"id": f"eq.{job_id}"},
        json_body=fields,
    )


async def _process_single_sheet(
    user_id: str,
    library_id: str,
    sheet: dict[str, Any],
    glyph_boxes: dict[int, list[tuple[str, int, tuple[int, int, int, int]]]],
) -> tuple[list[dict[str, Any]], bool, str | None]:
    sheet_num = int(sheet["sheet_number"])
    sheet_id = sheet["id"]
    await sb.rest_request(
        "PATCH",
        "sample_sheets",
        use_service_role=True,
        params={"id": f"eq.{sheet_id}"},
        json_body={"status": "processing", "review_notes": None},
    )
    raw = await sb.storage_download("samples", sheet["storage_path"])
    warped, sharpness, err_note = _normalize_sheet(raw)
    if warped is None:
        await sb.rest_request(
            "DELETE",
            "glyph_samples",
            use_service_role=True,
            params={"sheet_id": f"eq.{sheet_id}", "user_id": f"eq.{user_id}"},
        )
        await sb.rest_request(
            "PATCH",
            "sample_sheets",
            use_service_role=True,
            params={"id": f"eq.{sheet_id}"},
            json_body={"status": "needs_review", "review_notes": err_note},
        )
        return [], False, err_note

    boxes = glyph_boxes.get(sheet_num, [])
    sheet_records: list[dict[str, Any]] = []
    sheet_rows: list[dict[str, Any]] = []
    char_groups: dict[str, list[tuple[int, bytes]]] = {}

    for ch, variant, px_box in boxes:
        x0, y0, x1, y1 = px_box
        inner_box = (x0 + 3, y0 + 3, max(x0 + 4, x1 - 3), max(y0 + 4, y1 - 3))
        crop = warped.crop(inner_box)
        glyph, png_bytes = _extract_glyph_from_crop(crop)
        if glyph is None or png_bytes is None:
            continue
        area_red = glyph["reduccion_area"]
        ink_px = glyph["ink_pixels"]
        aspect_bad = glyph["width"] > glyph["height"] * 3.5 and ch not in "-_=+"
        flat_bar = glyph["width"] > 25 and glyph["height"] <= 6 and ch not in "-_=+.,"
        doubtful = area_red < 0 or area_red >= 0.45 or ink_px < 18 or aspect_bad or flat_bar
        ident = f"f{sheet_num}-{ord(ch):04x}-{variant}"
        record = {
            "id": ident,
            "tipo": "caracter",
            "texto": ch,
            "variante": variant,
            "ficha": sheet_num,
            "width": glyph["width"],
            "height": glyph["height"],
            "paths": glyph["paths"],
            "paths_original": glyph["paths_original"],
            "reduccion_area": area_red,
            "habilitada": not doubtful,
        }
        rec_idx = len(sheet_records)
        sheet_records.append(record)
        sheet_rows.append(
            {
                "user_id": user_id,
                "library_id": library_id,
                "sheet_id": sheet_id,
                "text": ch,
                "variant": variant,
                "vector_path": f"{user_id}/{library_id}/biblioteca.json#{ident}",
                "metrics": {
                    "width": glyph["width"],
                    "height": glyph["height"],
                    "reduccion_area": area_red,
                    "sharpness": round(sharpness, 2),
                },
                "quality_status": "needs_review" if doubtful else "accepted",
            }
        )
        if not aspect_bad:
            char_groups.setdefault(ch, []).append((rec_idx, png_bytes))

    if char_groups:
        items = list(char_groups.items())
        batches = [items[i : i + 10] for i in range(0, len(items), 10)]
        sem = asyncio.Semaphore(3)

        async def _run_batch(batch: list[tuple[str, list[tuple[int, bytes]]]]) -> dict[str, set[int]]:
            async with sem:
                return await _review_char_batch_with_openai(batch)

        batch_results = await asyncio.gather(*(_run_batch(b) for b in batches))
        merged_valid: dict[str, set[int]] = {}
        for res_map in batch_results:
            merged_valid.update(res_map)

        for ch_key, group in items:
            if ch_key not in merged_valid:
                continue
            valid_set = merged_valid[ch_key]
            for rec_idx, _ in group:
                is_ok = rec_idx in valid_set
                sheet_records[rec_idx]["habilitada"] = is_ok
                sheet_rows[rec_idx]["quality_status"] = "accepted" if is_ok else "excluded"

    expected_chars: list[str] = []
    seen_expected: set[str] = set()
    for ch, _, _ in boxes:
        if ch not in seen_expected:
            seen_expected.add(ch)
            expected_chars.append(ch)
    accepted_counts: dict[str, int] = {}
    for rec in sheet_records:
        if rec.get("habilitada"):
            ch_rec = rec.get("texto", "")
            accepted_counts[ch_rec] = accepted_counts.get(ch_rec, 0) + 1
    missing_chars = [ch for ch in expected_chars if accepted_counts.get(ch, 0) == 0]

    if len(sheet_records) == 0 and sheet_num in glyph_boxes:
        sheet_ok = False
        note = "No se pudieron extraer muestras legibles de esta ficha. Repítela con buena luz."
    elif missing_chars:
        sheet_ok = False
        chars_label = ", ".join(missing_chars)
        note = f"En la ficha {sheet_num} no hay ninguna muestra válida para: {chars_label}."
    else:
        sheet_ok = True
        note = None

    await sb.rest_request(
        "DELETE",
        "glyph_samples",
        use_service_role=True,
        params={"sheet_id": f"eq.{sheet_id}", "user_id": f"eq.{user_id}"},
    )
    for i in range(0, len(sheet_rows), 100):
        await sb.rest_request(
            "POST",
            "glyph_samples",
            use_service_role=True,
            json_body=sheet_rows[i : i + 100],
        )

    sheet_json_path = f"{user_id}/{library_id}/sheet-{sheet_num}.json"
    await sb.storage_upload(
        "libraries",
        sheet_json_path,
        json.dumps(sheet_records, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )
    await sb.rest_request(
        "PATCH",
        "sample_sheets",
        use_service_role=True,
        params={"id": f"eq.{sheet_id}"},
        json_body={"status": "accepted" if sheet_ok else "needs_review", "review_notes": note},
    )
    return sheet_records, sheet_ok, note


async def process_library_job(job_id: str, user_id: str, library_id: str) -> None:
    now_iso = lambda: datetime.now(timezone.utc).isoformat()
    try:
        await _update_job(job_id, status="processing", progress=5)
        await sb.rest_request(
            "PATCH",
            "handwriting_libraries",
            use_service_role=True,
            params={"id": f"eq.{library_id}", "user_id": f"eq.{user_id}"},
            json_body={"status": "processing"},
        )
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("missing_image_dependencies") from exc

        sheets = await sb.rest_request(
            "GET",
            "sample_sheets",
            use_service_role=True,
            params={
                "select": "id,sheet_number,storage_path",
                "library_id": f"eq.{library_id}",
                "user_id": f"eq.{user_id}",
                "order": "sheet_number.asc",
            },
        )
        if not sheets:
            raise RuntimeError("no_sheets_uploaded")

        glyph_boxes = _v2_glyph_boxes()
        library_records: list[dict[str, Any]] = []
        any_sheet_needs_review = False
        total = len(sheets)

        for idx, sheet in enumerate(sheets, start=1):
            sheet_records, sheet_ok, _ = await _process_single_sheet(
                user_id, library_id, sheet, glyph_boxes
            )
            library_records.extend(sheet_records)
            if not sheet_ok:
                any_sheet_needs_review = True
            await _update_job(job_id, progress=min(90, 10 + round(idx * 80 / total)))

        lib_storage_path = f"{user_id}/{library_id}/biblioteca.json"
        await sb.storage_upload(
            "libraries",
            lib_storage_path,
            json.dumps(library_records, ensure_ascii=False).encode("utf-8"),
            "application/json",
            upsert=True,
        )
        enabled_count = sum(1 for r in library_records if r["habilitada"])
        final_lib_status = "ready" if (not any_sheet_needs_review and enabled_count > 0) else "needs_review"
        await sb.rest_request(
            "PATCH",
            "handwriting_libraries",
            use_service_role=True,
            params={"id": f"eq.{library_id}", "user_id": f"eq.{user_id}"},
            json_body={"status": final_lib_status, "storage_path": lib_storage_path},
        )
        await _update_job(job_id, status="completed", progress=100, completed_at=now_iso())
    except Exception as exc:
        code = str(exc) if isinstance(exc, RuntimeError) else "processing_failed"
        await sb.rest_request(
            "PATCH",
            "handwriting_libraries",
            use_service_role=True,
            params={"id": f"eq.{library_id}", "user_id": f"eq.{user_id}"},
            json_body={"status": "failed"},
        )
        await _update_job(
            job_id,
            status="failed",
            error_code=code[:100],
            completed_at=now_iso(),
        )


@router.post("/libraries/{library_id}/process-sheet/{sheet_number}")
async def process_single_sheet_endpoint(
    library_id: str,
    sheet_number: int,
    user: AuthenticatedUser = Depends(get_current_user),
):
    """Serverless-safe synchronous processing for a single uploaded sheet."""
    if not (MIN_SHEET_NUMBER <= sheet_number <= MAX_SHEET_NUMBER):
        raise HTTPException(status_code=400, detail="Número de ficha no válido.")
    lib = await require_owned_library(library_id, user)
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Dependencias de imagen no disponibles.") from exc

    sheets = await sb.rest_request(
        "GET",
        "sample_sheets",
        use_service_role=True,
        params={
            "select": "id,sheet_number,storage_path",
            "library_id": f"eq.{lib['id']}",
            "user_id": f"eq.{user.id}",
            "sheet_number": f"eq.{sheet_number}",
            "limit": "1",
        },
    )
    if not sheets:
        raise HTTPException(status_code=404, detail=f"La ficha {sheet_number} no está subida todavía.")

    records, sheet_ok, note = await _process_single_sheet(
        user.id, lib["id"], sheets[0], _v2_glyph_boxes()
    )
    return {
        "sheet_number": sheet_number,
        "status": "accepted" if sheet_ok else "needs_review",
        "review_notes": note,
        "extracted_count": len(records),
        "accepted_count": sum(1 for r in records if r["habilitada"]),
    }


@router.post("/libraries/{library_id}/finalize")
async def finalize_library_endpoint(
    library_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    """Merge per-sheet extractions into biblioteca.json and mark library ready/needs_review."""
    lib = await require_owned_library(library_id, user)
    sheets = await sb.rest_request(
        "GET",
        "sample_sheets",
        use_service_role=True,
        params={
            "select": "id,sheet_number,status,review_notes",
            "library_id": f"eq.{lib['id']}",
            "user_id": f"eq.{user.id}",
            "order": "sheet_number.asc",
        },
    )
    uploaded_nums = {s["sheet_number"] for s in (sheets or [])}
    if len(uploaded_nums) < MIN_SHEETS_FOR_PROCESSING:
        missing = [n for n in range(1, MIN_SHEETS_FOR_PROCESSING + 1) if n not in uploaded_nums]
        raise HTTPException(status_code=400, detail=f"Faltan fichas por subir (faltan: {missing}).")

    library_records: list[dict[str, Any]] = []
    for sheet in sheets:
        if sheet["status"] != "accepted":
            continue
        sheet_json_path = f"{user.id}/{lib['id']}/sheet-{sheet['sheet_number']}.json"
        try:
            raw_json = await sb.storage_download("libraries", sheet_json_path)
            library_records.extend(json.loads(raw_json.decode("utf-8")))
        except HTTPException:
            continue

    lib_storage_path = f"{user.id}/{lib['id']}/biblioteca.json"
    await sb.storage_upload(
        "libraries",
        lib_storage_path,
        json.dumps(library_records, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )
    any_review = any(s["status"] != "accepted" for s in sheets)
    enabled_count = sum(1 for r in library_records if r.get("habilitada"))
    final_status = "ready" if (not any_review and enabled_count > 0) else "needs_review"

    # Estimate natural handwriting size (pt) from lowercase x-height glyphs on the 7 sheets.
    xheights_px: list[float] = []
    for rec in library_records:
        if not rec.get("habilitada") or rec.get("tipo") != "caracter":
            continue
        if rec.get("texto") not in "acemnorsuvwxz":
            continue
        orig = rec.get("paths_original") or rec.get("paths") or []
        ys = [pt[1] for loop in orig for pt in loop]
        if len(ys) >= 3:
            h_px = max(ys) - min(ys)
            if h_px > 4.0:
                xheights_px.append(h_px)
    estimated_size_pt = 15.0
    if xheights_px:
        xheights_px.sort()
        med_px = xheights_px[len(xheights_px) // 2]
        xh_mm = med_px / MM_TO_CANONICAL
        xh_pt = xh_mm * 72.0 / 25.4
        estimated_size_pt = round(max(10.0, min(20.0, xh_pt / 0.54)), 1)

    from backend.sheets import load_model_profile, _model_profile_path

    profile = await load_model_profile(user.id, lib["id"]) or {}
    profile["estimated_size_pt"] = estimated_size_pt
    await sb.storage_upload(
        "libraries",
        _model_profile_path(user.id, lib["id"]),
        json.dumps(profile, ensure_ascii=False).encode("utf-8"),
        "application/json",
        upsert=True,
    )

    updated = await sb.rest_request(
        "PATCH",
        "handwriting_libraries",
        use_service_role=True,
        params={"id": f"eq.{lib['id']}", "user_id": f"eq.{user.id}"},
        json_body={"status": final_status, "storage_path": lib_storage_path},
        prefer="return=representation",
    )
    return {
        "library": updated[0] if updated else {**lib, "status": final_status, "storage_path": lib_storage_path},
        "sheets": sheets,
        "sample_summary": {"total": len(library_records), "accepted": enabled_count},
        "model_profile": profile,
    }


@router.post("/libraries/{library_id}/process", status_code=202)
async def start_library_processing(
    library_id: str,
    background_tasks: BackgroundTasks,
    payload: ProcessRequest | None = None,
    user: AuthenticatedUser = Depends(get_current_user),
):
    lib = await require_owned_library(library_id, user)
    sheets = await sb.rest_request(
        "GET",
        "sample_sheets",
        user_token=user.access_token,
        params={
            "select": "id,sheet_number,status",
            "library_id": f"eq.{lib['id']}",
            "order": "sheet_number.asc",
        },
    )
    uploaded_nums = {s["sheet_number"] for s in (sheets or [])}
    if len(uploaded_nums) < MIN_SHEETS_FOR_PROCESSING:
        missing = [n for n in range(1, MIN_SHEETS_FOR_PROCESSING + 1) if n not in uploaded_nums]
        raise HTTPException(
            status_code=400,
            detail=f"Faltan fichas por subir antes de procesar (faltan: {missing}).",
        )

    jobs = await sb.rest_request(
        "POST",
        "processing_jobs",
        use_service_role=True,
        json_body={
            "user_id": user.id,
            "library_id": lib["id"],
            "status": "queued",
            "progress": 0,
            "attempts": 1,
        },
        prefer="return=representation",
    )
    job = jobs[0]
    await sb.rest_request(
        "PATCH",
        "handwriting_libraries",
        use_service_role=True,
        params={"id": f"eq.{lib['id']}"},
        json_body={"status": "queued"},
    )
    run_bg = payload.run_in_background if payload is not None else True
    if run_bg:
        background_tasks.add_task(process_library_job, job["id"], user.id, lib["id"])
    else:
        await process_library_job(job["id"], user.id, lib["id"])
        refreshed = await sb.rest_request(
            "GET",
            "processing_jobs",
            user_token=user.access_token,
            params={"select": "*", "id": f"eq.{job['id']}"},
        )
        if refreshed:
            job = refreshed[0]
    return {"job": job}


@router.get("/jobs/{job_id}")
async def get_job_status(
    job_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    jid = validate_uuid(job_id, "job_id")
    rows = await sb.rest_request(
        "GET",
        "processing_jobs",
        user_token=user.access_token,
        params={"select": "*", "id": f"eq.{jid}"},
    )
    if not rows or rows[0].get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Tarea no encontrada.")
    return {"job": rows[0]}
