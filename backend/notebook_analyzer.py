"""Analyze uploaded notebook page photos (odd/even) to estimate grid spacing, margins, and preview overlay."""
import base64
import io
from statistics import median
from typing import Literal

from PIL import Image, ImageOps


def _peak_positions(values: list[float], min_gap: int, threshold_factor: float = 1.6) -> list[int]:
    if not values:
        return []
    avg = sum(values) / len(values)
    cutoff = avg * threshold_factor
    peaks: list[int] = []
    i = 0
    n = len(values)
    while i < n:
        if values[i] >= cutoff:
            best_i = i
            while i + 1 < n and values[i + 1] >= cutoff:
                i += 1
                if values[i] > values[best_i]:
                    best_i = i
            if not peaks or best_i - peaks[-1] >= min_gap:
                peaks.append(best_i)
        i += 1
    return peaks


def analyze_notebook_page(data: bytes, side: Literal["odd", "even"]) -> dict:
    """Estimate A4 margins (mm), grid pitch (mm), and return a lightweight preview data URL."""
    with Image.open(io.BytesIO(data)) as original:
        photo = ImageOps.exif_transpose(original).convert("RGB")

    # Normalize to A4 aspect ratio (5 px/mm -> 1050 x 1485) for consistent mm measurements
    px_per_mm = 5.0
    work_w, work_h = 1050, 1485
    work = photo.resize((work_w, work_h), Image.Resampling.BICUBIC)
    gray = ImageOps.grayscale(work)
    pixels = gray.load()

    # Measure darkness relative to local row/column brightness to detect grid and margin lines
    row_scores: list[float] = []
    x_start, x_end = int(work_w * 0.15), int(work_w * 0.85)
    for y in range(work_h):
        dark_hits = 0
        for x in range(x_start, x_end, 4):
            if pixels[x, y] < 210:
                dark_hits += 1
        row_scores.append(float(dark_hits))

    col_scores: list[float] = []
    y_start, y_end = int(work_h * 0.15), int(work_h * 0.85)
    for x in range(work_w):
        dark_hits = 0
        for y in range(y_start, y_end, 4):
            if pixels[x, y] < 210:
                dark_hits += 1
        col_scores.append(float(dark_hits))

    h_peaks = _peak_positions(row_scores, min_gap=14, threshold_factor=1.35)
    v_peaks = _peak_positions(col_scores, min_gap=14, threshold_factor=1.35)

    # Estimate grid pitch in mm from horizontal line gaps (typically 4, 5, 7, or 8 mm)
    grid_mm = 5.0
    if len(h_peaks) >= 4:
        diffs = [
            (b - a) / px_per_mm
            for a, b in zip(h_peaks, h_peaks[1:])
            if 3.0 <= (b - a) / px_per_mm <= 12.0
        ]
        if diffs:
            grid_mm = round(median(diffs) * 2) / 2

    # Estimate top & bottom margins from detected grid/ruled lines
    top_mm = 22.0
    bottom_mm = 10.0
    if h_peaks:
        top_candidates = [p / px_per_mm for p in h_peaks if 8.0 <= p / px_per_mm <= 50.0]
        if top_candidates:
            top_mm = round(top_candidates[0], 1)
        bottom_candidates = [(work_h - p) / px_per_mm for p in h_peaks if 6.0 <= (work_h - p) / px_per_mm <= 45.0]
        if bottom_candidates:
            bottom_mm = round(bottom_candidates[-1], 1)

    # Estimate left & right margins (fallback to standard odd/even notebook defaults)
    left_mm = 25.0 if side == "odd" else 10.0
    right_mm = 10.0 if side == "odd" else 25.0
    if v_peaks:
        left_candidates = [p / px_per_mm for p in v_peaks if 8.0 <= p / px_per_mm <= 55.0]
        right_candidates = [(work_w - p) / px_per_mm for p in v_peaks if 6.0 <= (work_w - p) / px_per_mm <= 55.0]
        if left_candidates:
            left_mm = round(left_candidates[-1] if side == "odd" else left_candidates[0], 1)
        if right_candidates:
            right_mm = round(right_candidates[0] if side == "odd" else right_candidates[-1], 1)

    # Clamp to valid document margin range [5, 60]
    def clamp_margin(val: float) -> float:
        return round(min(60.0, max(5.0, val)), 1)

    preview = work.resize((630, 891), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    preview.save(buf, format="JPEG", quality=75, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    return {
        "side": side,
        "grid_mm": round(min(25.0, max(2.0, grid_mm)), 1),
        "margins": {
            "top": clamp_margin(top_mm),
            "bottom": clamp_margin(bottom_mm),
            "left": clamp_margin(left_mm),
            "right": clamp_margin(right_mm),
        },
        "preview_data_url": f"data:image/jpeg;base64,{b64}",
    }
