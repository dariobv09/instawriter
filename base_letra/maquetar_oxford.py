"""Maquetación Oxford persistente: negro, números separados, pasos exactos."""
import json
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from pypdf import PdfReader
from componer_oxford import OxfordWriter
R=Path(__file__).resolve().parent;OUT=R.parent/'output/pdf'
cfg=json.loads((R/'oxford_config.json').read_text(encoding='utf-8'))
target=OUT/f"clima-oxford-negro-{cfg['tamano_pt']:g}pt.pdf";c=canvas.Canvas(str(target),pagesize=A4,pageCompression=1)
c.setTitle(f"Clima - Oxford A4 - negro {cfg['tamano_pt']:g} pt");w=OxfordWriter(c,cfg['tamano_pt'],True,71)
raw=(R/'texto-clima-oxford.txt').read_text(encoding='utf-8').strip()
blocks=[]
for para in raw.split('\n\n'):
    ls=para.splitlines()
    if ls[0].isdigit():blocks.append(('numero',ls[0]));ls=ls[1:]
    blocks.append(('parrafo',' '.join(ls)))
left=cfg['inicio_x_mm']*mm;right=cfg['limite_derecho_mm']*mm
page=1;base=cfg['primera_base_mm'];placed=[];lines=[];prev=None;last_kind=None
for bi,(kind,content) in enumerate(blocks):
    shaped=[];row=[];width=0
    for token in content.split():
        bits=w.word(token);wi=w.width(bits)
        if row and width+cfg['tamano_pt']/3+wi>right-left:shaped.append(row);row=[];width=0
        row.append((token,bits,wi));width+=wi+(cfg['tamano_pt']/3 if width else 0)
    if row:shaped.append(row)
    for ri,row in enumerate(shaped):
        bits=[b for token,bs,wi in row for b in bs]
        asc=max(b[5] for b in bits)/mm;desc=max(0,max((b[2][3]-b[2][1])*b[3]-b[5] for b in bits)/mm)
        # No dejar un número solo al pie; reservar también el inicio del texto.
        reserve=10+2 if kind=='numero' else desc
        if base+max(desc,reserve)>cfg['limite_inferior_tinta_mm']:
            c.showPage();page+=1;base=cfg['primera_base_mm'];prev=None
        assert base-asc>=cfg['limite_superior_tinta_mm'],(page,base,asc)
        assert base+desc<=cfg['limite_inferior_tinta_mm']
        assert base%5==0
        if prev:assert prev['base']+prev['desc']<=base-asc+.05,('Solapamiento',page,base)
        line={'pagina':page,'bloque':bi,'tipo':kind,'fila':ri,'base_mm':base,'ascenso_mm':asc,'descenso_mm':desc}
        lines.append(line);x=left
        for token,bs,wi in row:
            w.draw(bs,x,A4[1]-base*mm);placed.append({'texto':token,'pagina':page,'bloque':bi,'x_mm':x/mm,'base_mm':base,'ancho_mm':wi/mm});x+=wi+cfg['tamano_pt']/3
        assert x-cfg['tamano_pt']/3<=right+.001
        prev={'base':base,'desc':desc}
        if ri<len(shaped)-1:base+=cfg['entre_lineas_mm']
    base+=cfg['numero_a_texto_mm'] if kind=='numero' else cfg['entre_parrafos_mm']
c.save()
assert [p['texto'] for p in placed]==raw.split()
assert len([b for b in blocks if b[0]=='numero'])==11
assert len([b for b in blocks if b[0]=='parrafo'])==23
reader=PdfReader(target)
for pg in reader.pages:
    assert not list(pg.images)
    assert abs(float(pg.mediabox.width)-A4[0])<.01
for a,b in zip(lines,lines[1:]):
    if a['pagina']!=b['pagina']:assert b['base_mm']==30;continue
    expected=10 if a['tipo']=='numero' or a['bloque']==b['bloque'] else 15
    assert b['base_mm']-a['base_mm']==expected
report={'configuracion':cfg,'paginas':page,'parrafos':23,'ejercicios':11,'palabras':len(placed),'texto_integro':True,'sin_imagenes':True,'pasos_verificados':True,'limites_tinta_verificados':True,'bytes':target.stat().st_size,'lineas':lines,'colocaciones':placed}
target.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print({k:v for k,v in report.items() if k not in ['lineas','colocaciones','configuracion']})
