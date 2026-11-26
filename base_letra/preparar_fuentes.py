from pathlib import Path
import hashlib, json, shutil
from PIL import Image

ROOT = Path(__file__).resolve().parent
TEMP = Path('C:/Users/DAROBA~1/AppData/Local/Temp')
NAMES = [
'ecbfe48c-960f-485f-b30c-a3a4984caf69.jpg',
'3caec16b-b3ff-4a01-9577-dd321f7513f8.png',
'50d2e465-f104-4e69-8b0d-e213e0171aff.png',
'f4251cea-369d-4fcb-a4d1-50716cbc3ed1.png',
'68a7a645-efba-4b7e-a744-1b3363b4fae1.png',
'158cd7ef-937f-4cbf-a532-68bb1fda7675.png',
'96f82844-6fd4-4592-92d8-e12c9b02e1fb.png',
'8fa53dc7-fd83-4b62-b4b3-404262eb7ac3.png',
'7f8a2d72-d445-4893-9a21-6179b5ff3222.png',
'4b6df8cf-7b3c-45c2-8d04-8643c428e5d8.png',
'0cce2e36-4fb7-4048-8c8a-802c2b0bd9e3.png',
'8a070b3b-7885-428e-aed7-27abd4247325.png']

def main():
    (ROOT/'fuentes').mkdir(parents=True,exist_ok=True)
    manifest, hashes = [], {}
    for n,name in enumerate(NAMES,1):
        src=TEMP/('codex-clipboard-'+name)
        digest=hashlib.sha256(src.read_bytes()).hexdigest()
        record={'foto':n,'archivo_original':src.name,'sha256':digest}
        if digest in hashes:
            record['duplicada_de']=hashes[digest]
        else:
            hashes[digest]=n
            dest=ROOT/'fuentes'/f'foto_{n:02d}{src.suffix}'
            if not dest.exists(): shutil.copy2(src,dest)
            record.update(ruta=dest.relative_to(ROOT).as_posix(),tamano_px=list(Image.open(dest).size))
        manifest.append(record)
    (ROOT/'fuentes.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__': main()
