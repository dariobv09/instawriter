"""Analyze A4 notebook model photos to extract margins, line spacing, and word/letter gaps."""
import io
from statistics import median
from typing import Any
from fastapi import HTTPException

A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0
MIN_A4_RATIO = 1.22
MAX_A4_RATIO = 1.62


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _median(vals: list[float], default: float) -> float:
    if not vals:
        return default
    s = sorted(vals)
    mid = len(s) // 2
    if len(s) % 2 == 1:
        return float(s[mid])
    return float((s[mid - 1] + s[mid]) / 2.0)


def _percentile(vals: list[float], pct: float, default: float) -> float:
    if not vals:
        return default
    s = sorted(vals)
    idx = int(round((len(s) - 1) * pct))
    idx = max(0, min(len(s) - 1, idx))
    return float(s[idx])


def natural_rhythm(gray):
    from PIL import Image, ImageChops, ImageFilter

    w, h = 600, round(600*gray.height/gray.width)
    if not 120 <= h <= 1800:
        raise HTTPException(422, "Usa una foto con varios renglones completos.")
    image = gray.resize((w,h),Image.Resampling.BILINEAR)
    raw = ImageChops.subtract(image.filter(ImageFilter.GaussianBlur(7)),image).tobytes()
    border = 55
    counts = [sum(a > 23 for a in raw[y*w+border:(y+1)*w-border]) for y in range(h)]
    smoothed = [sum(counts[max(0,y-3):y+4])/7 for y in range(h)]
    threshold = max(6,median(smoothed)*.67)
    peaks = []
    for y in range(10,h-10):
        if smoothed[y] >= threshold and smoothed[y] == max(smoothed[y-6:y+7]):
            if not peaks or y-peaks[-1] > 10:
                peaks.append(y)
    pitches = [b-a for a,b in zip(peaks,peaks[1:]) if 12 <= b-a <= 90]
    if len(pitches) < 2:
        raise HTTPException(422, "Usa una foto con buena luz y al menos tres líneas manuscritas.")
    pitch = median(pitches)
    pitches = [p for p in pitches if .72*pitch <= p <= 1.28*pitch]
    if len(pitches) < 2:
        raise HTTPException(422, "Las líneas se distinguen mal. Prueba con una foto más recta y nítida.")
    pitch = median(pitches)
    word_gaps, letter_gaps, heights = [], [], []
    for peak in peaks:
        radius = max(3,round(pitch*.31))
        band = range(max(0,peak-radius),min(h,peak+radius+1))
        active = [y for y in band if counts[y] >= max(4,smoothed[peak]*.45)]
        if active:
            heights.append(len(active))
        columns = [x for x in range(border,w-border)
                   if any(raw[y*w+x] > 24 for y in band)]
        for a,b in zip(columns,columns[1:]):
            gap = b-a-1
            if .24*pitch <= gap <= 1.5*pitch:
                word_gaps.append(gap)
            elif 0 < gap < .24*pitch:
                letter_gaps.append(gap)
    return {
        "margins":{"top":22,"bottom":10,"left":25,"right":10},
        "spacing_mm":round(_clamp(pitch/max(1,_median(heights,pitch*.6))*3.3,7,14),1),
        "size_pt":15.0,
        "word_spacing_factor":round(_clamp(_median(word_gaps,pitch*.37)/(pitch*.37),.65,1.8),2),
        "letter_spacing_factor":round(_clamp(_median(letter_gaps,pitch*.1)/(pitch*.1),.6,1.8),2),
        "lines_detected":len(peaks),
        "dimensions":{"width":gray.width,"height":gray.height},
    }


def analyze_a4_notebook_page(image_bytes: bytes, *, allow_crop: bool = False) -> dict[str, Any]:
    """Validate A4 portrait proportions and measure margins, line spacing, and text spacing."""
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="El análisis de carillas no está disponible en este entorno.",
        ) from exc

    try:
        with Image.open(io.BytesIO(image_bytes)) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("L")
    except Exception as exc:
        raise HTTPException(status_code=400, detail="No se pudo leer la imagen de la carilla.") from exc

    orig_w, orig_h = im.size
    if orig_w < 450 or orig_h < 600:
        raise HTTPException(
            status_code=400,
            detail="La resolución de la carilla A4 es demasiado baja. Sube una foto más nítida.",
        )
    if allow_crop:
        return natural_rhythm(im)
    ratio = orig_h / float(orig_w)
    full_page = MIN_A4_RATIO <= ratio <= MAX_A4_RATIO
    if not full_page:
        raise HTTPException(
            status_code=422,
            detail="La carilla modelo debe tener formato A4 vertical (proporción 210 × 297 mm).",
        )

    # Normalize working resolution (~0.5 mm/px) for fast, consistent analysis.
    w = 420
    h = max(1, int(round(w * ratio)))
    if h > 1800:
        raise HTTPException(422, "Usa una foto de una página o de varios renglones completos.")
    work = im.resize((w, h), Image.Resampling.BILINEAR)
    raw = work.tobytes()

    mm_per_px_x = A4_WIDTH_MM / float(w)
    mm_per_px_y = A4_HEIGHT_MM / float(h)

    # Estimate paper brightness (85th percentile) and isolate handwritten ink.
    hist = work.histogram()
    target_rank = int(w * h * 0.85)
    acc = 0
    bg = 240.0
    for val, count in enumerate(hist):
        acc += count
        if acc >= target_rank:
            bg = float(val)
            break
    cutoff = bg - max(32.0, 0.25 * bg)

    bx = max(3, int(w * 0.015))
    by = max(3, int(h * 0.015))

    rows_ink: list[list[int]] = []
    for y in range(h):
        if y < by or y >= h - by:
            rows_ink.append([])
            continue
        offset = y * w
        xs = [x for x in range(bx, w - bx) if raw[offset + x] < cutoff]
        # Suppress continuous full-width printed grid lines.
        if len(xs) > int(w * 0.72):
            rows_ink.append([])
        else:
            rows_ink.append(xs)

    min_row_ink = max(2, int(w * 0.004))
    active_rows = [len(xs) >= min_row_ink for xs in rows_ink]

    merge_gap_px = max(1, int(round(1.5 / mm_per_px_y)))
    min_line_h_px = max(2, int(round(1.2 / mm_per_px_y)))
    raw_bands: list[tuple[int, int]] = []
    start = None
    for y, active in enumerate(active_rows):
        if active and start is None:
            start = y
        elif not active and start is not None:
            raw_bands.append((start, y))
            start = None
    if start is not None:
        raw_bands.append((start, h))

    merged: list[tuple[int, int]] = []
    for y0, y1 in raw_bands:
        if merged and y0 - merged[-1][1] <= merge_gap_px:
            merged[-1] = (merged[-1][0], y1)
        else:
            merged.append((y0, y1))

    lines = [(y0, y1) for y0, y1 in merged if (y1 - y0) >= min_line_h_px]
    if not lines:
        raise HTTPException(
            status_code=422,
            detail="No se detectaron suficientes renglones. Usa una foto con buena luz y al menos tres líneas manuscritas.",
        )

    line_lefts: list[float] = []
    line_rights: list[float] = []
    line_heights_px: list[float] = []
    letter_gaps_px: list[float] = []
    word_gaps_px: list[float] = []

    for y0, y1 in lines:
        col_set: set[int] = set()
        for y in range(y0, y1):
            col_set.update(rows_ink[y])
        if not col_set:
            continue
        x0 = min(col_set)
        x1 = max(col_set)
        line_lefts.append(float(x0))
        line_rights.append(float(x1))
        lh = float(y1 - y0)
        line_heights_px.append(lh)

        gaps: list[int] = []
        g_start = None
        for x in range(x0, x1 + 1):
            on = x in col_set
            if not on and g_start is None:
                g_start = x
            elif on and g_start is not None:
                gaps.append(x - g_start)
                g_start = None

        word_thresh = max(2.0, lh * 0.35)
        max_gap = lh * 4.5
        for g in gaps:
            if g <= 0 or g > max_gap:
                continue
            if g >= word_thresh:
                word_gaps_px.append(float(g))
            else:
                letter_gaps_px.append(float(g))

    if not line_lefts:
        raise HTTPException(
            status_code=422,
            detail="No se pudieron medir los márgenes de la carilla A4.",
        )

    top_mm = round(_clamp(lines[0][0] * mm_per_px_y, 5.0, 60.0), 1)
    bottom_mm = round(_clamp((h - lines[-1][1]) * mm_per_px_y, 5.0, 60.0), 1)
    left_mm = round(_clamp(_percentile(line_lefts, 0.08, line_lefts[0]) * mm_per_px_x, 5.0, 60.0), 1)
    right_mm = round(_clamp((w - _percentile(line_rights, 0.92, line_rights[-1])) * mm_per_px_x, 5.0, 60.0), 1)

    centers_mm = [((y0 + y1) * 0.5) * mm_per_px_y for y0, y1 in lines]
    diffs_mm = [b - a for a, b in zip(centers_mm, centers_mm[1:]) if 4.0 <= (b - a) <= 25.0]
    spacing_mm = round(_clamp(_median(diffs_mm, 10.0) * 2.0, 8.0, 50.0) / 2.0, 1)

    med_lh_px = _median(line_heights_px, 10.0)
    med_lh_mm = med_lh_px * mm_per_px_y
    size_pt = round(_clamp(med_lh_mm * 72.0 / 25.4, 10.0, 20.0), 1)

    word_ratio = _median(word_gaps_px, med_lh_px * 0.5) / max(1.0, med_lh_px)
    word_spacing_factor = round(_clamp(word_ratio / 0.5, 0.6, 2.0), 2)

    letter_ratio = _median(letter_gaps_px, med_lh_px * 0.08) / max(1.0, med_lh_px)
    letter_spacing_factor = round(_clamp(letter_ratio / 0.08, 0.5, 2.5), 2)

    return {
        "margins": {
            "top": top_mm,
            "bottom": bottom_mm,
            "left": left_mm,
            "right": right_mm,
        },
        "spacing_mm": spacing_mm,
        "size_pt": size_pt,
        "word_spacing_factor": word_spacing_factor,
        "letter_spacing_factor": letter_spacing_factor,
        "lines_detected": len(lines),
        "dimensions": {"width": orig_w, "height": orig_h},
    }
