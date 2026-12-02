"""Render a vector proof from the rebuilt private handwriting bank."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random
import unicodedata

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent
if __name__ == "__main__":
    from suavizar_contorno import smooth_outline
else:
    from base_letra.suavizar_contorno import smooth_outline


def render(records, text, output, *, size_pt=15, spacing_mm=25*25.4/72,
           ink="blue", word_spacing_factor=1, letter_spacing_factor=1,
           margins_odd=None, margins_even=None, seed=26, title="Prueba de escritura manuscrita"):
    banks = {kind: defaultdict(list) for kind in ("caracter", "union", "palabra")}
    for record in records:
        if record["habilitada"]:
            banks[record["tipo"]][record["texto"]].append(record)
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

    def shape(token):
        pieces = []
        while token:
            if token in banks["palabra"]:
                label, bank = token, banks["palabra"]
            elif token[:2] in banks["union"]:
                label, bank = token[:2], banks["union"]
            else:
                label, bank = token[0], banks["caracter"]
            variants = bank[label]
            candidates = [r for r in variants if r["id"] != previous.get(label)] or variants
            chosen = rng.choice(candidates)
            previous[label] = chosen["id"]
            base = unicodedata.normalize("NFD", label)
            upper = any(c.isupper() or c in "bdhklfit" for c in base)
            accents = any(unicodedata.combining(c) for c in base)
            descender = any(c in "gjpqy" for c in base)
            down = .58 if descender else 0
            up = 1.53 if upper else 1.0
            if accents:
                up += .35
            if len(label) == 1 and (label.isdigit() or label in "¿?¡!()"):
                up = 1.52
            if label in ".,":
                up, down = (.19, .23) if label == "," else (.19, 0)
            elif label in (":", ";"):
                up, down = .85, (.2 if label == ";" else 0)
            elif label in ("'", '"'):
                up, down = .42, 0
            elif label in ("-", "_"):
                up, down = .19, 0
            scale = font_height*(up+down)/chosen["height"]
            rise = chosen["height"]*scale-font_height*down
            if label in ("-", "_", "'", '"'):
                scale = min(scale, font_height*.95/chosen["width"])
                rise = font_height * {"-":.59,"_":.02,"'":1.5,'"':1.5}[label]
            pieces.append((chosen, scale, rise))
            token = token[len(label):]
        return pieces

    def draw_word(pdf, parts, x, y):
        for record, scale, rise in parts:
            path = pdf.beginPath()
            key = record["id"]
            if key not in outlines:
                outlines[key] = [smooth_outline(contour) for contour in record["paths"] if len(contour)>=3]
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
            pdf.drawPath(path,stroke=0,fill=1,fillMode=0)
            x += record["width"]*scale+gap

    pdf = canvas.Canvas(output if hasattr(output,"write") else str(output),
                        pagesize=A4,pageCompression=1,invariant=1)
    pdf.setTitle(title)
    page_width, page_height = A4
    mm = 72/25.4
    line_height = max(spacing_mm*mm,font_height*2.7)
    page = 1
    color = (.08,.15,.41) if ink == "blue" else (.08,.08,.08)

    def page_bounds():
        margins = (margins_odd if page%2 else margins_even) or margins_odd
        if not margins:
            return 62,page_width-53,page_height-75,54
        return (margins["left"]*mm,page_width-margins["right"]*mm,
                page_height-margins["top"]*mm-font_height*2,
                margins["bottom"]*mm+font_height*.7)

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
            width = sum(r["width"]*scale+gap for r,scale,_ in parts)-gap
            if width > right-left:
                raise ValueError(f"Palabra demasiado ancha para A4: {token}")
            if x+width > right:
                advance(line_height)
            draw_word(pdf,parts,x,y)
            x += width+6*size_pt/15*word_spacing_factor
    pdf.save()
    return page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("texto",type=Path)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("--banco",type=Path,default=ROOT/"fichas_v2"/"biblioteca.json")
    args = parser.parse_args()
    render(json.loads(args.banco.read_text(encoding="utf-8")),
           args.texto.read_text(encoding="utf-8"),args.pdf)
