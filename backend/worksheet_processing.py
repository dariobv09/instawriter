"""Read the current five-page template and assemble a private handwriting bank."""
import io
import json
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException
from PIL import Image, ImageFilter, ImageOps
from starlette.concurrency import run_in_threadpool

from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.libraries import get_library_detail, require_owned_library
from backend.legacy_worksheet import MISSING_ALLOWED, read_legacy_worksheet
from backend.worksheet import ALPHABETS, MARKERS, worksheet_cells
from base_letra.reconstruir_base import components, ink_mask, outline

router = APIRouter(prefix="/api/libraries", tags=["handwriting"])
PX_PER_MM = 5
PAGE_SIZE = (210*PX_PER_MM,297*PX_PER_MM)
VERSION = "ink-v1"


def perspective(source, target):
    """Solve the eight perspective coefficients for Pillow's inverse mapping."""
    matrix = []
    for (x,y),(u,v) in zip(source,target):
        matrix.extend(([x,y,1,0,0,0,-u*x,-u*y,u],
                       [0,0,0,x,y,1,-v*x,-v*y,v]))
    for col in range(8):
        pivot = max(range(col,8),key=lambda row: abs(matrix[row][col]))
        matrix[col],matrix[pivot] = matrix[pivot],matrix[col]
        divisor = matrix[col][col]
        if abs(divisor) < 1e-8:
            raise ValueError("No se pudo corregir la perspectiva de la ficha.")
        matrix[col] = [value/divisor for value in matrix[col]]
        for row in range(8):
            if row != col:
                factor = matrix[row][col]
                matrix[row] = [a-factor*b for a,b in zip(matrix[row],matrix[col])]
    return tuple(row[-1] for row in matrix)


def rectify(photo, page):
    small = photo.copy()
    small.thumbnail((460,620))
    w,h = small.size
    gray = ImageOps.grayscale(small)
    points = []
    for x,y in MARKERS:
        x0,x1 = (0,w//4) if x < 100 else (3*w//4,w)
        y0,y1 = (0,h//4) if y > 150 else (3*h//4,h)
        corner = gray.crop((x0,y0,x1,y1)).point(lambda p: 255 if p < 78 else 0)
        candidates = []
        for group in components(corner):
            if not 16 <= len(group) <= 390:
                continue
            xs,ys = zip(*group)
            bw,bh = max(xs)-min(xs)+1,max(ys)-min(ys)+1
            if .56 <= bw/bh <= 1.8 and len(group)/(bw*bh) >= .73:
                cx,cy = x0+sum(xs)/len(xs),y0+sum(ys)/len(ys)
                distance = (cx-x/210*w)**2+(cy-(297-y)/297*h)**2
                candidates.append((distance,cx,cy))
        if not candidates:
            raise ValueError("No se ven las cuatro marcas negras. Usa la plantilla actual y fotografía toda la hoja.")
        _,cx,cy = min(candidates)
        points.append((cx*photo.width/w,cy*photo.height/h))
    ideal = [(x*PX_PER_MM,(297-y)*PX_PER_MM) for x,y in MARKERS]
    flat = photo.transform(PAGE_SIZE, Image.Transform.PERSPECTIVE,
                           perspective(ideal,points), Image.Resampling.BICUBIC,
                           fillcolor=(255,255,255))
    if any(max(flat.getpixel(((60+15*i)*PX_PER_MM,10*PX_PER_MM))) < 100
           for i in range(1,6) if i != page) or min(flat.getpixel(((60+15*page)*PX_PER_MM,10*PX_PER_MM))) > 100:
        raise ValueError(f"La foto no coincide con la página {page} de la plantilla actual.")
    return flat


def read_worksheet(raw, page):
    if not 1 <= page <= 5:
        raise ValueError("Número de ficha no válido.")
    with Image.open(io.BytesIO(raw)) as original:
        photo = ImageOps.exif_transpose(original).convert("RGB")
    try:
        flat = rectify(photo,page)
    except ValueError as exc:
        legacy = read_legacy_worksheet(photo,page)
        if legacy is not None:
            return legacy
        raise ValueError(
            "No se pudo identificar esta página. Si usas fichas LETRA-V2, prueba con la foto original "
            "y comprueba el orden. Para fotos nuevas, usa la plantilla actual y deja visibles sus marcas negras."
        ) from exc
    records = []
    for index,(kind,label,(x,y,width,height)) in enumerate(worksheet_cells(page)):
        box = (round((x+.4)*PX_PER_MM),round((297-y-height+.4)*PX_PER_MM),
               round((x+width-.4)*PX_PER_MM),round((297-y-.4)*PX_PER_MM))
        mask = ink_mask(flat.crop(box))
        groups = components(mask)
        if not groups or len(groups[0]) < (4 if label in ".,:;\"'" else 9):
            continue
        cleaned = Image.new("L",mask.size)
        for group in groups:
            if len(group) < 2:
                continue
            for point in group:
                cleaned.putpixel(point,255)
        bounds = cleaned.getbbox()
        cleaned = cleaned.crop(bounds)
        smooth = cleaned.resize((cleaned.width*2,cleaned.height*2),Image.Resampling.BICUBIC)
        paths = outline(smooth.filter(ImageFilter.GaussianBlur(.65)).point(lambda p: 255 if p > 122 else 0))
        if paths:
            records.append(dict(id=f"{page}-{index}",tipo=kind,texto=label,habilitada=True,
                                width=cleaned.width,height=cleaned.height,paths=paths))
    return records


def sheet_bank_path(user_id, library_id, source_path):
    key = sha256(source_path.encode()).hexdigest()[:20]
    return f"{user_id}/{library_id}/{VERSION}/sheet-{key}.json"


async def get_sheets(lib, user):
    return await sb.rest_request("GET","sample_sheets",user_token=user.access_token,
                                 params={"library_id":f"eq.{lib['id']}",
                                         "sheet_number":"lte.5","order":"sheet_number.asc"}) or []


@router.post("/{library_id}/process-sheet/{page}")
async def process_sheet(library_id: str, page: int, user: AuthenticatedUser = Depends(get_current_user)):
    lib = await require_owned_library(library_id,user)
    sheet = next((s for s in await get_sheets(lib,user) if s["sheet_number"] == page),None)
    if not sheet:
        raise HTTPException(404,"Primero sube la foto de esa ficha.")
    raw = await sb.storage_download("samples",sheet["storage_path"])
    try:
        records = await run_in_threadpool(read_worksheet,raw,page)
        minimum = (40,40,40,5,6)[page-1]
        if len(records) < minimum:
            raise ValueError("Hay pocas muestras legibles. Rellena las casillas y vuelve a fotografiar la ficha.")
        expected = ALPHABETS[page-1] if page <= 3 else ("PEI" if page == 5 else "")
        found = {record["texto"] for record in records}
        optional = MISSING_ALLOWED.get(page,set()) if any(r["id"].startswith("legacy-") for r in records) else set()
        missing = [label for label in expected if label not in found and label not in optional]
        if missing:
            raise ValueError("Faltan muestras legibles para " + " ".join(missing) + ".")
    except (ValueError,OSError) as exc:
        status,notes = "needs_review",str(exc)
    else:
        await sb.storage_upload("libraries",sheet_bank_path(user.id,lib["id"],sheet["storage_path"]),
                                json.dumps(records,ensure_ascii=False).encode(),"application/json")
        status,notes = "accepted",None
    await sb.rest_request("PATCH","sample_sheets",use_service_role=True,
                          params={"id":f"eq.{sheet['id']}","storage_path":f"eq.{sheet['storage_path']}"},
                          json_body={"status":status,"review_notes":notes})
    return {"status":status,"review_notes":notes}


@router.post("/{library_id}/finalize")
async def finalize(library_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    lib = await require_owned_library(library_id,user)
    sheets = await get_sheets(lib,user)
    records = []
    for sheet in sheets:
        if sheet["status"] != "accepted":
            continue
        try:
            raw = await sb.storage_download("libraries",sheet_bank_path(user.id,lib["id"],sheet["storage_path"]))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            await sb.rest_request("PATCH","sample_sheets",use_service_role=True,
                                  params={"id":f"eq.{sheet['id']}","storage_path":f"eq.{sheet['storage_path']}"},
                                  json_body={"status":"needs_review","review_notes":"Vuelve a procesar esta ficha con la plantilla actual."})
        else:
            records.extend(json.loads(raw))
    current = await get_sheets(lib,user)
    if [(s["id"],s["storage_path"]) for s in sheets] != [(s["id"],s["storage_path"]) for s in current]:
        raise HTTPException(409,"Las fichas cambiaron mientras se preparaba la biblioteca. Inténtalo otra vez.")
    ready = len(current)==5 and all(s["status"]=="accepted" for s in current)
    fields = {"status":"ready" if ready else "needs_review"}
    if ready:
        data = json.dumps(records,ensure_ascii=False).encode()
        digest = sha256(data).hexdigest()[:24]
        path = f"{user.id}/{lib['id']}/{VERSION}/bank-{digest}.json"
        await sb.storage_upload("libraries",path,data,"application/json")
        fields["storage_path"] = path
    await sb.rest_request("PATCH","handwriting_libraries",use_service_role=True,
                          params={"id":f"eq.{lib['id']}"},json_body=fields)
    detail = await get_library_detail(lib["id"],user)
    if ready:
        detail["sample_summary"] = {"total":len(records),"accepted":len(records),"needs_review":0,"excluded":0}
    return detail
