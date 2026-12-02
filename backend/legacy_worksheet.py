"""Compatibility reader for calibrated LETRA-V2 photos.

The printed title identifies the page and registers its position. The
extraction itself uses the same geometry and ink processing as the local tool.
"""
from PIL import Image

from backend.legacy_headings import HEADINGS
from base_letra.reconstruir_base import extract_geometry, ink_mask, legacy_boxes

SIZE = (1536, 2048)
MISSING_ALLOWED = {2: {"Í"}, 3: {"&"}}


def register(photo, page):
    if abs(photo.width / photo.height - .75) > .035:
        return None
    small = photo.resize((384, 512), Image.Resampling.BICUBIC)
    box, encoded = HEADINGS[page]
    reference = tuple(int(row, 16) for row in encoded.split())
    width, height = box[2]-box[0], box[3]-box[1]
    margin = 10
    area = small.crop((box[0]-margin,box[1]-margin,box[2]+margin,box[3]+margin))
    mask = ink_mask(area)
    rows = []
    for y in range(mask.height):
        rows.append(sum(1 << x for x in range(mask.width) if mask.getpixel((x,y))))
    bit_mask = (1 << width)-1
    best = (0,0,0)
    for dy in range(-margin,margin+1):
        for dx in range(-margin,margin+1):
            bits = [(rows[dy+margin+y] >> (dx+margin)) & bit_mask for y in range(height)]
            intersection = sum((a&b).bit_count() for a,b in zip(reference,bits))
            union = sum((a|b).bit_count() for a,b in zip(reference,bits))
            score = intersection/union
            if score > best[0]:
                best = (score,dx,dy)
    score,dx,dy = best
    if score < .58:
        return None
    return dx*4,dy*4


def read_legacy_worksheet(photo, page):
    offset = register(photo,page)
    if offset is None:
        return None
    calibrated = photo if photo.size == SIZE else photo.resize(SIZE,Image.Resampling.BICUBIC)
    dx,dy = offset
    records = []
    for index,(label,_,box,kind,enabled) in enumerate(legacy_boxes(page)):
        if not enabled:
            continue
        x1,y1,x2,y2 = box
        extracted = extract_geometry(calibrated,(x1+dx,y1+dy,x2+dx,y2+dy))
        if extracted is None:
            continue
        cleaned,_,paths = extracted
        records.append(dict(id=f"legacy-{page}-{index}",tipo=kind,texto=label,habilitada=True,
                            width=cleaned.width,height=cleaned.height,paths=paths))
    return records
