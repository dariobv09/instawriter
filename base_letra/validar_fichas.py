import json,hashlib,statistics,math,io
from pathlib import Path
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from componer_vectorial import Writer
R=Path(__file__).resolve().parent;D=R/'fichas_v2';OUT=R.parent/'output/pdf'
rs=json.loads((D/'biblioteca.json').read_text(encoding='utf-8'));active=[r for r in rs if r['habilitada']]
for s in json.loads((D/'fuentes.json').read_text()):assert hashlib.sha256((D/s['ruta']).read_bytes()).hexdigest()==s['sha256']
assert len({r['id'] for r in rs})==len(rs)
for r in rs:
    assert r['paths'] and r['paths_original'],r['id']
    assert all(math.isfinite(n) for p in r['paths'] for point in p for n in point)
    assert 0<=r['reduccion_area']<.5,(r['id'],r['reduccion_area'])
c=canvas.Canvas(io.BytesIO());a=Writer(c,16,False,24);b=Writer(c,16,True,24)
for ch in 'aeimnPEI':
    ids=[]
    for k in range(15):
        aa=a.item(ch,a.bank);bb=b.item(ch,b.bank)
        assert aa[0]['id']==bb[0]['id'] and aa[2:]==bb[2:]
        ids.append(aa[0]['id'])
    assert all(x!=y for x,y in zip(ids,ids[1:]))
for name in ['prueba-trazo-y-variantes.pdf','intelixencia-artificial-fichas-vectorial-16pt.pdf']:
    pdf=PdfReader(OUT/name)
    for page in pdf.pages:assert len(page.images)==0,'El PDF no debe contener imágenes rasterizadas'
report={'muestras':len(rs),'habilitadas':len(active),'apartadas':len(rs)-len(active),'caracteres_habilitados':len({r['texto'] for r in active if r['tipo']=='caracter'}),'mediana_reduccion_area':statistics.median(r['reduccion_area'] for r in active),'originales_verificados':5,'pdf_sin_imagenes':True,'escala_y_base_conservadas':True,'variantes_sin_repeticion_consecutiva':True}
(D/'validacion.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(report)
