"""Exercise the browser's API flow against in-memory Supabase substitutes."""
import asyncio
import io
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.append(str(ROOT/"tmp"/"vercel-test-deps"))

from fastapi import HTTPException
import httpx
from PIL import Image, ImageDraw

from app import app
from backend import supabase_client as sb
from backend.auth import AuthenticatedUser, get_current_user
from backend.worksheet import MARKERS, worksheet_cells
from backend.worksheet_processing import perspective

USER = str(uuid4())
LIBRARY = str(uuid4())


def photo(page):
    image = Image.new("RGB",(1050,1485),"white")
    draw = ImageDraw.Draw(image)
    for x,y in (*MARKERS,(60+15*page,287)):
        draw.rectangle((x*5-10,(297-y)*5-10,x*5+10,(297-y)*5+10),fill="black")
    for _, label,(x,y,w,h) in worksheet_cells(page):
        left,top = int(x*5),int((297-y-h)*5)
        draw.line((left+5,top+int(h*5)-13,left+int(w*5)-5,top+int(h*5)-13),
                  fill="#d3dce2")
        if label == ".":
            draw.ellipse((left+15,top+25,left+19,top+29),fill="#17275b")
        else:
            draw.line((left+13,top+28,left+20,top+10,left+27,top+28),
                      fill="#17275b",width=3)
    ideal = [(0,0),(1049,0),(0,1484),(1049,1484)]
    skew = [(31,25),(1015,6),(15,1459),(1037,1471)]
    return image_bytes(image.transform(image.size,Image.Transform.PERSPECTIVE,
                       perspective(skew,ideal),Image.Resampling.BICUBIC,
                       fillcolor="white"))


def image_bytes(image):
    data = io.BytesIO()
    image.save(data,format="PNG")
    return data.getvalue()


def natural_photo():
    image = Image.new("RGB",(800,600),"white")
    draw = ImageDraw.Draw(image)
    for row in range(7):
        for word in range(5):
            for char in range(4):
                x,y = 50+word*120+char*14,60+row*65
                draw.line((x,y+21,x+5,y,x+10,y+20),fill="#17275b",width=4)
    return image_bytes(image)


async def run(legacy_dir=None):
    def sheet_photo(page):
        return photo(page) if legacy_dir is None else (legacy_dir/f"ficha-{page}.jpeg").read_bytes()

    content_type = "image/png" if legacy_dir is None else "image/jpeg"
    filename = "page.png" if legacy_dir is None else "page.jpeg"
    library = dict(id=LIBRARY,user_id=USER,name="Prueba",status="draft",storage_path=None)
    sheets,documents,objects = {},{},{}
    current_user = AuthenticatedUser(USER,"test@example.com","test", None)

    async def rest(method,table,**options):
        body = options.get("json_body",{})
        params = options.get("params",{})
        if table == "handwriting_libraries":
            if method == "PATCH":
                library.update(body)
            return [library.copy()]
        if table == "sample_sheets":
            if method == "POST":
                number = body["sheet_number"]
                sheets[number] = body | {"id":str(uuid4())}
                return [sheets[number]]
            if method == "PATCH":
                for sheet in sheets.values():
                    if params["id"] == "eq."+sheet["id"] and params["storage_path"] == "eq."+sheet["storage_path"]:
                        sheet.update(body)
            return [s.copy() for s in sheets.values()]
        if table == "documents":
            if method == "POST":
                documents[body["id"]] = body
            if params.get("id"):
                return [documents[params["id"][3:]]]
            return list(documents.values())
        return []

    async def upload(bucket,path,data,content_type,**options):
        objects[bucket,path] = data

    async def download(bucket,path):
        if (bucket,path) not in objects:
            raise HTTPException(404)
        return objects[bucket,path]

    app.dependency_overrides[get_current_user] = lambda: current_user
    try:
        with patch.object(sb,"rest_request",rest), patch.object(sb,"storage_upload",upload), \
             patch.object(sb,"storage_download",download):
         async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            base = f"/api/libraries/{LIBRARY}"
            assert (await client.get("/")).status_code == 200
            assert (await client.get("/api/templates/plantilla.pdf")).content.startswith(b"%PDF")
            assert (await client.get("/api/templates/pagina-6.pdf")).status_code == 404
            wrong = await client.post(base+"/sheets",data={"sheet_number":"1"},
                                files={"file":(filename,sheet_photo(2),content_type)})
            assert wrong.status_code == 201, wrong.text
            assert (await client.post(base+"/process-sheet/1")).json()["status"] == "needs_review"
            for page in range(1,6):
                sent = await client.post(base+"/sheets",data={"sheet_number":str(page)},
                                   files={"file":(filename,sheet_photo(page),content_type)})
                assert sent.status_code == 201, sent.text
                processed = await client.post(base+f"/process-sheet/{page}")
                assert processed.json()["status"] == "accepted", processed.text
            profile = await client.post(base+"/model-sheets",data={"side":"odd"},
                                  files={"file":("natural.png",natural_photo(),"image/png")})
            assert profile.status_code == 201, profile.text
            combined = profile.json()["model_profile"]["combined"]
            assert combined["word_spacing_factor"] != 1
            finalized = await client.post(base+"/finalize")
            assert finalized.json()["library"]["status"] == "ready", finalized.text
            if legacy_dir is not None:
                import json
                original_bank = json.loads((legacy_dir.parent/"biblioteca.json").read_text(encoding="utf-8"))
                web_bank = json.loads(objects["libraries",library["storage_path"]])
                fields = ("tipo","texto","width","height","paths")
                def geometry(records):
                    return sorted(tuple(record[field] for field in fields)
                                  for record in records if record["habilitada"])
                assert geometry(web_bank) == geometry(original_bank)
            payload = dict(library_id=LIBRARY,text="Camino cerca del río. El agua cambia.",ink="blue")
            generated = await client.post("/api/documents/generate",json=payload)
            assert generated.status_code == 200, generated.text
            data = generated.json()
            visible = await client.get(data["preview_url"])
            downloaded = await client.get(data["download_url"])
            assert visible.content.startswith(b"%PDF") and visible.content == downloaded.content
            assert visible.headers["content-disposition"].startswith("inline")
            assert downloaded.headers["content-disposition"].startswith("attachment")
            changed = await client.post("/api/documents/generate",json=payload | {
                "return_pdf":True,"margins_odd":{"left":55},
                "word_spacing_factor":combined["word_spacing_factor"]})
            assert changed.status_code == 200 and changed.content != visible.content
            assert (await client.post("/api/documents/generate",json=payload | {"text":"🙂"})).status_code == 422
            outsider = AuthenticatedUser(str(uuid4()),"other@example.com","test",None)
            app.dependency_overrides[get_current_user] = lambda: outsider
            assert (await client.get(data["preview_url"])).status_code == 404
    finally:
        app.dependency_overrides.clear()
    mode = "LETRA-V2, contornos iguales a la extracción local" if legacy_dir else "plantilla nueva con perspectiva"
    print(f"PASS: {mode}, muestra natural, PDF, márgenes y acceso privado")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]) if len(sys.argv)>1 else None))
