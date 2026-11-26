import csv,hashlib,json,sqlite3
from pathlib import Path
from collections import Counter
from PIL import Image
R=Path(__file__).resolve().parent
sources=json.loads((R/'fuentes.json').read_text(encoding='utf-8'))
for s in sources:
    if 'ruta'in s:assert hashlib.sha256((R/s['ruta']).read_bytes()).hexdigest()==s['sha256']
rows=[json.loads(l) for l in (R/'muestras.jsonl').read_text(encoding='utf-8').splitlines()]
ids={r['id'] for r in rows};assert len(ids)==len(rows)
sizes={s['foto']:s['tamano_px'] for s in sources if 'ruta'in s}
empty_reviewed=[]
for index,row in enumerate(rows):
    if row['padre']:assert row['padre'] in ids
    x1,y1,x2,y2=row['caja_px'];w,h=sizes[row['foto']]
    assert 0<=x1<x2<=w and 0<=y1<y2<=h,row['id']
    for kind in ['tinta','original']:
        relative=Path(row[kind]);assert not relative.is_absolute() and '..' not in relative.parts
        path=R/relative
        with Image.open(path) as im:
            assert im.size==(x2-x1,y2-y1),(row['id'],kind)
            if kind=='tinta':
                assert im.mode=='RGBA'
                if row['estado']=='revisado' and not im.getchannel('A').getbbox():empty_reviewed.append(row['id'])
    if (index+1)%2000==0:print(f'{index+1} registros comprobados',flush=True)
assert not empty_reviewed,empty_reviewed
db=sqlite3.connect(R/'caligrafia.sqlite3')
assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
assert db.execute('SELECT COUNT(*) FROM muestras').fetchone()[0]==len(rows)
db.close()
coverage=list(csv.DictReader((R/'cobertura.csv').open(encoding='utf-8-sig')))
assert sum(int(r['muestras']) for r in coverage)==sum(r['tipo']=='caracter' for r in rows)
report={'resultado':'correcto','registros':len(rows),'archivos_png_comprobados':len(rows)*2,
        'revisados':dict(Counter(r['tipo'] for r in rows if r['estado']=='revisado')),
        'alcance':'Integridad, rutas, dimensiones, transparencia, procedencia y coherencia de índices. No sustituye la revisión visual de la segmentación.'}
(R/'validacion.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False))
