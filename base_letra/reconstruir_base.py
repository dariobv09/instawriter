"""Rebuild the private handwriting bank from the LETRA-V2 photos."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import shutil

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent
SHEETS = ("381", "382", "373", "374", "375")
TABLES = {
    1: [[(356,480),(740,483),(336,1466),(730,1472)],
        [(879,483),(1263,482),(877,1402),(1285,1409)]],
    2: [[(194,418),(637,406),(201,1554),(656,1550)],
        [(803,394),(1267,367),(823,1478),(1298,1467)]],
    3: [[(221,448),(672,435),(237,1662),(695,1660)],
        [(837,427),(1294,406),(861,1660),(1330,1660)]],
}
# Reviewed crops in the supplied, full-resolution photographs.
WORDS = {
    4: [(152,694,233,751,"casa"),(260,692,352,750,"camino"),
        (360,691,474,750,"mañana"),(484,690,624,776,"pequeño"),
        (645,688,747,767,"lluvia"),(764,685,906,781,"trabajo"),
        (923,685,1083,747,"escribir")],
    5: [(172,1342,261,1425,"balón"),(278,1342,360,1425,"playa"),
        (376,1342,501,1425,"palabra"),(511,1342,645,1425,"pequena"),
        (688,1341,825,1425,"intelixencia"),(846,1341,976,1425,"artificial")],
}
NATURAL = {
    1: [(108,7,231,69,"Coruña"),(243,9,301,65,"ten"),
        (46,82,125,133,"como"),(133,76,216,132,"efeto"),
        (371,220,438,289,"A"),(456,221,573,288,"Coruña")],
    2: [(56,44,183,102,"Fortes"),(191,54,311,103,"ventos"),
        (42,491,152,565,"Estas"),(172,493,297,565,"imaxes"),
        (580,491,688,564,"efectos")],
    3: [(130,90,362,157,"precipitacións"),(707,87,926,158,"climograma")],
    4: [(165,34,285,79,"Montes"),(299,35,391,79,"de")],
}
# Sheet 5 contains additional exemplars for three otherwise variable capitals.
CAPITALS = (
    [(322,472),(478,476),(632,476),(795,470),(940,467),(1103,459),(1256,451)],
    [(328,614),(484,615),(634,612),(778,610),(917,607),(1110,603),(1255,599)],
    [(348,755),(496,751),(641,750),(768,750),(957,748),(1099,744),(1260,742)],
)
JOINS = [
    (148,193,"la"), (207,247,"le"), (256,288,"li"), (298,333,"lo"),
    (340,379,"lu"), (398,450,"ma"), (464,518,"me"), (536,582,"mi"),
    (588,635,"mo"), (647,704,"mu"), (732,780,"br"), (793,842,"pr"),
    (858,903,"tr"), (923,969,"ch"), (992,1025,"ll"), (1032,1083,"rr"),
]
REVIEW = {(1,"u",3),(2,"A",3),(2,"K",4),(2,"M",4),(2,"Ñ",2),
          (2,"W",3),(2,"W",4),(3,"0",1),(3,"1",2),(3,"1",3),
          (3,"2",4),(3,"(",2),(5,"P",5),(1,"é",3),(1,"ú",4),(3,"9",1),
          (5,"E",5),(5,"I",5),(5,"I",6),(5,"I",7)}


def table_point(corners, column, row):
    return tuple((1-row)*((1-column)*a+column*b)+row*((1-column)*c+column*d)
                 for a,b,c,d in zip(*corners))


def ink_mask(crop, natural=False):
    if natural:
        gray = ImageOps.grayscale(crop)
        r, g, b = crop.split()
        blue = ImageChops.subtract(b, ImageChops.darker(r, g))
        chroma = ImageChops.multiply(blue.point(lambda p: 255 if p > 9 else 0),
                                     gray.point(lambda p: 255 if p < 164 else 0))
        if sum(chroma.histogram()[1:]) > 25:
            return chroma
    gray = ImageOps.grayscale(crop)
    histogram = gray.histogram()
    total = 0
    background = 255
    for value, count in enumerate(histogram):
        total += count
        if total >= crop.width * crop.height * .75:
            background = value
            break
    return gray.point(lambda p: 255 if p < background - max(44, background * .28) else 0)


def components(mask):
    width, height = mask.size
    ink = {(i % width, i // width) for i, pixel in enumerate(mask.tobytes()) if pixel}
    groups = []
    while ink:
        pending = [ink.pop()]
        group = set(pending)
        while pending:
            x, y = pending.pop()
            for point in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if point in ink:
                    ink.remove(point)
                    group.add(point)
                    pending.append(point)
        groups.append(group)
    return sorted(groups, key=len, reverse=True)


def outline(mask):
    edges = defaultdict(list)
    pixels = set().union(*components(mask))
    for x, y in sorted(pixels):
        if (x,y-1) not in pixels: edges[x,y].append((x+1,y))
        if (x+1,y) not in pixels: edges[x+1,y].append((x+1,y+1))
        if (x,y+1) not in pixels: edges[x+1,y+1].append((x,y+1))
        if (x-1,y) not in pixels: edges[x,y+1].append((x,y))
    paths = []
    while edges:
        start = point = next(iter(edges))
        loop = []
        while point in edges:
            loop.append(point)
            targets = edges[point]
            target = targets.pop(0)
            if not targets:
                del edges[point]
            point = target
            if point == start:
                break
        if point != start or len(loop) < 8:
            continue
        corners = []
        for i, (x,y) in enumerate(loop):
            px,py = loop[i-1]
            nx,ny = loop[(i+1) % len(loop)]
            if (x-px,y-py) != (nx-x,ny-y):
                corners.append([x/2,y/2])
        if len(corners) >= 3:
            paths.append(corners)
    return paths


def extract_geometry(image, box, *, natural=False):
    crop = image.crop(tuple(map(round,box)))
    mask = ink_mask(crop, natural)
    groups = components(mask)
    if not groups:
        return None
    cleaned = Image.new("L", crop.size)
    for group in groups:
        if len(group) < max(3, len(groups[0]) * .019):
            continue
        xs, ys = zip(*group)
        if max(xs)-min(xs) > crop.width * .9 and max(ys)-min(ys) < 4:
            continue
        for point in group:
            cleaned.putpixel(point,255)
    bounds = cleaned.getbbox()
    if not bounds:
        return None
    cleaned = cleaned.crop(bounds)
    smooth = cleaned.resize((cleaned.width*2,cleaned.height*2), Image.Resampling.BICUBIC)
    paths = outline(smooth.filter(ImageFilter.GaussianBlur(.65)).point(lambda p: 255 if p > 122 else 0))
    if not paths:
        return None
    return cleaned, bounds, paths


def extract(image, box, label, kind, source, variant, dest, enabled=True):
    extracted = extract_geometry(image, box, natural=source.startswith("texto"))
    if extracted is None:
        return None
    cleaned, bounds, paths = extracted
    ident = f"{source}-{kind}-{label.encode('utf-8').hex()}-{variant}"
    relative = f"muestras/{ident}.png"
    ink = Image.new("RGBA",cleaned.size,(20,37,105,0))
    ink.putalpha(cleaned)
    ink.save(dest / relative)
    return dict(id=ident,tipo=kind,texto=label,variante=variant,fuente=source,
                ficha=int(source[-1]) if source.startswith("ficha") else None,
                caja_foto=list(map(round,box)),recorte_interior=bounds,width=cleaned.width,
                height=cleaned.height,paths=paths,paths_original=paths,tinta=relative,
                habilitada=enabled)


def legacy_boxes(page):
    """Crop positions and reviewed sample decisions for the calibrated LETRA-V2 layout."""
    from backend.worksheet import ALPHABETS

    if page <= 3:
        groups = TABLES[page]
        alphabet = ALPHABETS[page-1]
        for index, char in enumerate(alphabet):
            column, row = index % 2, index // 2
            row_count = len(alphabet[column::2])
            for variant in range(1,5):
                box = (*table_point(groups[column],(variant-1+.10)/4,(row-.05)/row_count),
                       *table_point(groups[column],(variant-.12)/4,(row+.93)/row_count))
                enabled = (page,char,variant) not in REVIEW and (page,char) not in {(2,"Í"),(3,"&")}
                yield char, variant, box, "caracter", enabled
    if page == 5:
        for char, points in zip("PEI",CAPITALS):
            for variant,(x,y) in enumerate(points,5):
                yield char, variant, (x-26,y-28,x+26,y+23), "caracter", (5,char,variant) not in REVIEW
    if page == 4:
        for index,(x1,x2,label) in enumerate(JOINS,1):
            yield label, index, (x1,516,x2,590), "union", True
    for index,(*box,label) in enumerate(WORDS.get(page,()),1):
        enabled = (page==5 and label!="intelixencia") or label in {"casa","escribir"}
        yield label, index, box, "palabra", enabled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("originales", type=Path, help="Carpeta con los diez JPEG originales")
    parser.add_argument("--destino", type=Path, default=ROOT / "fichas_v2")
    args = parser.parse_args()
    dest = args.destino
    (dest / "fuentes").mkdir(parents=True,exist_ok=True)
    (dest / "muestras").mkdir(exist_ok=True)
    sources = {}
    manifest = {}
    for family, files in (
        ("ficha",[f"WhatsApp Image 2026-11-24 at 16.21.{code}.jpeg" for code in SHEETS]),
        ("texto",[f"textoxeo{i}.jpeg" for i in range(1,6)]),
    ):
        for index, name in enumerate(files,1):
            key = f"{family}-{index}"
            source = args.originales / name
            stored = dest / "fuentes" / f"{key}.jpeg"
            shutil.copyfile(source,stored)
            with Image.open(stored) as original:
                sources[key] = ImageOps.exif_transpose(original).convert("RGB")
            manifest[key] = dict(archivo=name,sha256=sha256(stored.read_bytes()).hexdigest(),
                                 dimensiones=sources[key].size,
                                 uso="comparación independiente" if key == "texto-5" else "extracción")
    if any(sources[f"ficha-{i}"].size != (1536,2048) for i in range(1,6)):
        raise ValueError("Las coordenadas corresponden a los JPEG LETRA-V2 de 1536 × 2048.")
    records = []

    def add(source,label,variant,box,kind="caracter",enabled=True):
        sample = extract(sources[source],box,label,kind,source,variant,dest,enabled)
        if sample:
            records.append(sample)

    from backend.worksheet import ALPHABETS
    for page in range(1,6):
        for label,variant,box,kind,enabled in legacy_boxes(page):
            add(f"ficha-{page}",label,variant,box,kind,enabled)
    for page, boxes in NATURAL.items():
        for index,(*box,label) in enumerate(boxes,1):
            # Text crops are kept for review before automatic substitution.
            add(f"texto-{page}",label,index,box,"palabra",enabled=False)

    (dest / "fuentes.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    (dest / "biblioteca.json").write_text(json.dumps(records,ensure_ascii=False),encoding="utf-8")
    active = Counter(r["tipo"] for r in records if r["habilitada"])
    chars = Counter(r["texto"] for r in records if r["habilitada"] and r["tipo"]=="caracter")
    missing = sorted(set("".join(ALPHABETS))-chars.keys())
    print(f"{len(records)} recortes; activos {dict(active)}; cobertura {len(chars)}; sin muestra activa {missing}")

    for source in sources:
        items = [r for r in records if r["fuente"]==source]
        if not items:
            continue
        catalog = Image.new("RGB",(850,((len(items)+7)//8)*65),"white")
        draw = ImageDraw.Draw(catalog)
        for i,r in enumerate(items):
            x,y = i%8*106,i//8*65
            draw.text((x+4,y+2),f'{r["texto"]} {r["variante"]}',fill="black" if r["habilitada"] else "red")
            glyph = Image.open(dest/r["tinta"]).convert("RGBA")
            glyph.thumbnail((97,44))
            catalog.paste(glyph,(x+4,y+17),glyph)
        catalog.save(dest/f"revision-{source}.png")


if __name__ == "__main__":
    import sys

    sys.path.insert(0,str(ROOT.parent))
    main()
