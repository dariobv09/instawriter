"""Render a vector proof from the rebuilt private handwriting bank."""
import argparse
from collections import defaultdict
import json
from math import sin
from pathlib import Path
import random
from statistics import median
import unicodedata

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent
if __name__ == "__main__":
    from suavizar_contorno import inset_outline, signed_area, smooth_outline
else:
    from base_letra.suavizar_contorno import inset_outline, signed_area, smooth_outline


def clean_variants(label, variants):
    if label not in {"o","O","z","Z"}:
        return variants
    clean = [r for r in variants if sum(signed_area(p)>0 for p in r["paths"]) == 1]
    return clean or variants


def proportions(label):
    base = unicodedata.normalize("NFD", label)
    up = 1.53 if any(c.isupper() or c in "bdhklfit" for c in base) else 1.0
    down = .58 if any(c in "gjpqy" for c in base) else 0
    if any(unicodedata.combining(c) for c in base):
        up += .35
    if len(label) == 1 and (label.isdigit() or label in "¿?¡!()"):
        up = 1.52
    return {
        ".":(.19,0), ",":(.25,.23), ":":(.85,0), ";":(.85,.2),
        "'":(.42,0), '"':(.42,0), "-":(.19,0), "_":(.19,0),
    }.get(label,(up,down))


def render(records, text, output, *, size_pt=15, spacing_mm=25*25.4/72,
           ink="blue", word_spacing_factor=1, letter_spacing_factor=1,
           margins_odd=None, margins_even=None, seed=26, title="Prueba de escritura manuscrita",
           collect_boxes=False):
    banks = {kind: defaultdict(list) for kind in ("caracter", "union", "palabra")}
    for record in records:
        if record["habilitada"]:
            banks[record["tipo"]][record["texto"]].append(record)
    for label, variants in banks["caracter"].items():
        banks["caracter"][label] = clean_variants(label, variants)
    typical_widths = {
        label: median(r["width"]/r["height"] for r in variants)*sum(proportions(label))
        for label,variants in banks["caracter"].items()
    }
    for kind in ("palabra","union"):
        for label,variants in banks[kind].items():
            typical = sum(typical_widths.get(char,.5) for char in label)
            height = sum(proportions(label))
            banks[kind][label] = [r for r in variants
                                  if .76*typical <= r["width"]/r["height"]*height <= 1.45*typical]
    text = unicodedata.normalize("NFC", text)
    missing = sorted(set(text)-banks["caracter"].keys()-{" ", "\t", "\r", "\n"})
    if missing:
        raise ValueError(f"Faltan muestras activas para {', '.join(missing)}")
    if not text.strip():
        raise ValueError("Escribe un texto para generar el documento.")
    rng = random.Random(seed)
    previous = {}
    outlines = {}
    font_height = 8.5 * size_pt / 15
    gap = .6 * size_pt / 15 * letter_spacing_factor

    def _pair_kerning(prev_label, next_label):
        unit = size_pt / 15
        if next_label in {".", ",", ";", ":", "!", "?"}:
            return -0.25 * unit
        if prev_label in {"T", "V", "W", "Y", "P", "F", "f", "r", "v", "w", "y"} and next_label in {
            "a", "e", "i", "o", "u", "á", "é", "í", "ó", "ú"
        }:
            return -0.45 * unit
        if prev_label.isalpha() and next_label.isalpha() and prev_label.islower() and next_label.islower():
            return rng.uniform(-0.35, -0.1) * unit
        return 0.0

    def shape(token):
        pieces = []
        while token:
            if banks["palabra"].get(token):
                label, bank = token, banks["palabra"]
            elif banks["union"].get(token[:2]):
                label, bank = token[:2], banks["union"]
            else:
                label, bank = token[0], banks["caracter"]
            variants = bank[label]
            candidates = [r for r in variants if r["id"] != previous.get(label)] or variants
            chosen = rng.choice(candidates)
            previous[label] = chosen["id"]
            up, down = proportions(label)
            scale = font_height*(up+down)/chosen["height"] * float(chosen.get("scale_fix", 1.0))
            rise = chosen["height"]*scale-font_height*down
            if label in ("-", "_", "'", '"'):
                scale = min(scale, font_height*.95/chosen["width"])
                rise = font_height * {"-":.59,"_":.02,"'":1.5,'"':1.5}[label]
            kern = _pair_kerning(pieces[-1][0]["texto"], label) if pieces else 0.0
            pieces.append((chosen, scale, rise, kern))
            token = token[len(label):]
        return pieces

    def draw_word(pdf, parts, x, y):
        unit = size_pt / 15
        word_tilt = rng.uniform(-0.45, 0.45)
        for index, (record, scale, rise, kern) in enumerate(parts):
            if index:
                x += kern
            path = pdf.beginPath()
            comma = record["texto"] == ","
            key = (record["id"],scale)
            if key not in outlines:
                outlines[key] = [smooth_outline(contour) for contour in record["paths"] if len(contour)>=3]
                if record["texto"] not in {".", ","}:
                    outlines[key] = [inset_outline(loop,min(.95,.22/scale))
                                     for loop in outlines[key]]
            for contour in outlines[key]:
                previous = contour[-1]
                first = contour[0]
                origin = ((previous[0]+first[0])/2, (previous[1]+first[1])/2)
                path.moveTo(x+origin[0]*scale, y+rise-origin[1]*scale)
                for i, current in enumerate(contour):
                    following = contour[(i+1) % len(contour)]
                    end = ((current[0]+following[0])/2, (current[1]+following[1])/2)
                    c1 = tuple(a+(b-a)*2/3 for a,b in zip(origin,current))
                    c2 = tuple(a+(b-a)*2/3 for a,b in zip(end,current))
                    path.curveTo(x+c1[0]*scale,y+rise-c1[1]*scale,
                                 x+c2[0]*scale,y+rise-c2[1]*scale,
                                 x+end[0]*scale,y+rise-end[1]*scale)
                    origin = end
                path.close()
            delta = rng.uniform(-0.025, 0.025)
            ink_rgb = tuple(min(0.95, max(0.03, c + delta)) for c in color)
            pdf.setFillColorRGB(*ink_rgb)
            if comma:
                pdf.setStrokeColorRGB(*ink_rgb)
                pdf.setLineWidth(.23*unit)
                pdf.setLineJoin(1)
            jitter_y = 0.0 if record["texto"] in {".", ","} else (rng.uniform(-0.45, 0.45) * unit + sin(x * 0.025) * 0.35 * unit)
            angle = 0.0 if record["texto"] in {".", ",", ":", ";"} else (word_tilt + rng.uniform(-0.65, 0.65))
            cx = x + record["width"] * scale * 0.5
            cy = y + rise - record["height"] * scale * 0.5
            pdf.saveState()
            pdf.translate(cx, cy + jitter_y)
            pdf.rotate(angle)
            pdf.translate(-cx, -cy)
            pdf.drawPath(path,stroke=comma,fill=1,fillMode=0)
            pdf.restoreState()
            if collect_boxes:
                gw = record["width"] * scale
                gh = record["height"] * scale
                boxes.append({
                    "page": page,
                    "x0": round(x / page_width, 4),
                    "y0": round(1.0 - (y + rise) / page_height, 4),
                    "x1": round((x + gw) / page_width, 4),
                    "y1": round(1.0 - (y + rise - gh) / page_height, 4),
                    "record_id": record["id"],
                    "texto": record["texto"],
                    "tipo": record["tipo"],
                    "scale": round(scale, 4),
                })
            x += record["width"]*scale+gap

    pdf = canvas.Canvas(output if hasattr(output,"write") else str(output),
                        pagesize=A4,pageCompression=1,invariant=1)
    pdf.setTitle(title)
    page_width, page_height = A4
    mm = 72/25.4
    line_height = spacing_mm * mm + font_height * 1.45
    page = 1
    boxes = []
    color = (.08,.15,.41) if ink == "blue" else (.08,.08,.08)

    def page_bounds():
        margins = (margins_odd if page%2 else margins_even) or margins_odd
        if not margins:
            return 62,page_width-53,page_height-75,54
        return (margins["left"]*mm,page_width-margins["right"]*mm,
                page_height-margins["top"]*mm-font_height*1.53,
                margins["bottom"]*mm+font_height*.58)

    left,right,top,bottom = page_bounds()
    x,y = left,top
    pdf.setFillColorRGB(*color)

    def advance(distance):
        nonlocal x,y,page,left,right,top,bottom
        x,y = left,y-distance
        if y < bottom:
            pdf.showPage()
            page += 1
            left,right,top,bottom = page_bounds()
            x,y = left,top
            pdf.setFillColorRGB(*color)

    lines = text.strip().splitlines()
    for index,line in enumerate(lines):
        if index:
            advance(line_height if line.strip() else line_height*.44)
        for token in line.split():
            parts = shape(token)
            width = sum(r["width"]*scale+gap+kern for r,scale,_,kern in parts)-gap
            if width > right-left:
                raise ValueError(f"Palabra demasiado ancha para A4: {token}")
            if x+width > right:
                advance(line_height)
                if x+width > right:
                    x = max(left, right - width)
            draw_word(pdf,parts,x,y)
            x += width+6*size_pt/15*word_spacing_factor
    pdf.save()
    if collect_boxes:
        return page, boxes
    return page


def _cubic_points(p0, p1, p2, p3, steps=5):
    pts = []
    for s in range(1, steps + 1):
        t = s / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def render_preview_png(records, text, *, page_num=1, width_px=960, size_pt=15,
                       spacing_mm=25*25.4/72, ink="blue", word_spacing_factor=1,
                       letter_spacing_factor=1, margins_odd=None, margins_even=None,
                       seed=26):
    """Render a single A4 page as a crisp PNG image matching `render()` layout."""
    import io
    from math import cos, radians, sin as msin
    from PIL import Image, ImageDraw

    page_width, page_height = A4
    height_px = round(width_px * page_height / page_width)
    px_scale = width_px / page_width

    banks = {kind: defaultdict(list) for kind in ("caracter", "union", "palabra")}
    for record in records:
        if record["habilitada"]:
            banks[record["tipo"]][record["texto"]].append(record)
    for label, variants in banks["caracter"].items():
        banks["caracter"][label] = clean_variants(label, variants)
    typical_widths = {
        label: median(r["width"]/r["height"] for r in variants)*sum(proportions(label))
        for label, variants in banks["caracter"].items()
    }
    for kind in ("palabra", "union"):
        for label, variants in banks[kind].items():
            typical = sum(typical_widths.get(char, .5) for char in label)
            height = sum(proportions(label))
            banks[kind][label] = [r for r in variants
                                  if .76*typical <= r["width"]/r["height"]*height <= 1.45*typical]
    text = unicodedata.normalize("NFC", text)
    rng = random.Random(seed)
    previous = {}
    outlines = {}
    font_height = 8.5 * size_pt / 15
    gap = .6 * size_pt / 15 * letter_spacing_factor
    unit = size_pt / 15

    def _pair_kerning(prev_label, next_label):
        if next_label in {".", ",", ";", ":", "!", "?"}:
            return -0.25 * unit
        if prev_label in {"T", "V", "W", "Y", "P", "F", "f", "r", "v", "w", "y"} and next_label in {
            "a", "e", "i", "o", "u", "á", "é", "í", "ó", "ú"
        }:
            return -0.45 * unit
        if prev_label.isalpha() and next_label.isalpha() and prev_label.islower() and next_label.islower():
            return rng.uniform(-0.35, -0.1) * unit
        return 0.0

    def shape(token):
        pieces = []
        while token:
            if banks["palabra"].get(token):
                label, bank = token, banks["palabra"]
            elif banks["union"].get(token[:2]):
                label, bank = token[:2], banks["union"]
            else:
                label, bank = token[0], banks["caracter"]
            variants = bank[label]
            candidates = [r for r in variants if r["id"] != previous.get(label)] or variants
            chosen = rng.choice(candidates)
            previous[label] = chosen["id"]
            up, down = proportions(label)
            scale = font_height*(up+down)/chosen["height"] * float(chosen.get("scale_fix", 1.0))
            rise = chosen["height"]*scale-font_height*down
            if label in ("-", "_", "'", '"'):
                scale = min(scale, font_height*.95/chosen["width"])
                rise = font_height * {"-":.59,"_":.02,"'":1.5,'"':1.5}[label]
            kern = _pair_kerning(pieces[-1][0]["texto"], label) if pieces else 0.0
            pieces.append((chosen, scale, rise, kern))
            token = token[len(label):]
        return pieces

    img = Image.new("RGB", (width_px, height_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    mm = 72/25.4
    line_height = spacing_mm * mm + font_height * 1.45
    page = 1
    color = (.08, .15, .41) if ink == "blue" else (.08, .08, .08)

    def page_bounds():
        margins = (margins_odd if page % 2 else margins_even) or margins_odd
        if not margins:
            return 62, page_width - 53, page_height - 75, 54
        return (margins["left"]*mm, page_width - margins["right"]*mm,
                page_height - margins["top"]*mm - font_height*1.53,
                margins["bottom"]*mm + font_height*.58)

    left, right, top, bottom = page_bounds()
    x, y = left, top

    def advance(distance):
        nonlocal x, y, page, left, right, top, bottom
        x, y = left, y - distance
        if y < bottom:
            page += 1
            left, right, top, bottom = page_bounds()
            x, y = left, top

    def draw_word_png(parts, wx, wy):
        word_tilt = rng.uniform(-0.45, 0.45)
        for index, (record, scale, rise, kern) in enumerate(parts):
            if index:
                wx += kern
            key = (record["id"], scale)
            if key not in outlines:
                outlines[key] = [smooth_outline(contour) for contour in record["paths"] if len(contour) >= 3]
                if record["texto"] not in {".", ","}:
                    outlines[key] = [inset_outline(loop, min(.95, .22/scale)) for loop in outlines[key]]
            delta = rng.uniform(-0.025, 0.025)
            ink_rgb = tuple(int(round(min(0.95, max(0.03, c + delta)) * 255)) for c in color)
            jitter_y = 0.0 if record["texto"] in {".", ","} else (rng.uniform(-0.45, 0.45) * unit + sin(wx * 0.025) * 0.35 * unit)
            angle = 0.0 if record["texto"] in {".", ",", ":", ";"} else (word_tilt + rng.uniform(-0.65, 0.65))
            if page == page_num:
                cx = wx + record["width"] * scale * 0.5
                cy = wy + rise - record["height"] * scale * 0.5
                rad = radians(angle)
                ca, sa = cos(rad), msin(rad)
                contours = sorted(outlines[key], key=lambda c: abs(signed_area(c)), reverse=True)
                for contour in contours:
                    prev_pt = contour[-1]
                    first_pt = contour[0]
                    origin = ((prev_pt[0] + first_pt[0]) / 2, (prev_pt[1] + first_pt[1]) / 2)
                    poly = []
                    for i, current in enumerate(contour):
                        following = contour[(i + 1) % len(contour)]
                        end = ((current[0] + following[0]) / 2, (current[1] + following[1]) / 2)
                        c1 = tuple(a + (b - a) * 2 / 3 for a, b in zip(origin, current))
                        c2 = tuple(a + (b - a) * 2 / 3 for a, b in zip(end, current))
                        for px_pt, py_pt in _cubic_points(
                            (wx + origin[0]*scale, wy + rise - origin[1]*scale),
                            (wx + c1[0]*scale, wy + rise - c1[1]*scale),
                            (wx + c2[0]*scale, wy + rise - c2[1]*scale),
                            (wx + end[0]*scale, wy + rise - end[1]*scale),
                        ):
                            dx, dy = px_pt - cx, py_pt - cy
                            rx = cx + dx * ca - dy * sa
                            ry = cy + jitter_y + dx * sa + dy * ca
                            poly.append((rx * px_scale, (page_height - ry) * px_scale))
                        origin = end
                    if len(poly) >= 3:
                        fill = (255, 255, 255) if signed_area(contour) < 0 else ink_rgb
                        draw.polygon(poly, fill=fill)
            wx += record["width"]*scale + gap

    for index, line in enumerate(text.strip().splitlines()):
        if index:
            advance(line_height if line.strip() else line_height * .44)
        for token in line.split():
            parts = shape(token)
            width = sum(r["width"]*scale + gap + kern for r, scale, _, kern in parts) - gap
            if width > right - left:
                raise ValueError(f"Palabra demasiado ancha para A4: {token}")
            if x + width > right:
                advance(line_height)
                if x + width > right:
                    x = max(left, right - width)
            draw_word_png(parts, x, y)
            x += width + 6*size_pt/15*word_spacing_factor
            if page > page_num:
                break
        if page > page_num:
            break

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("texto",type=Path)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("--banco",type=Path,default=ROOT/"fichas_v2"/"biblioteca.json")
    args = parser.parse_args()
    render(json.loads(args.banco.read_text(encoding="utf-8")),
           args.texto.read_text(encoding="utf-8"),args.pdf)
