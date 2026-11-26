"""Oxford 5 mm: márgenes alternos y exportación de las dos primeras caras."""
import json,math,argparse
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from pypdf import PdfReader
from componer_oxford import OxfordWriter
R=Path(__file__).resolve().parent;OUT=R.parent/'output/pdf'
cfg=json.loads((R/'oxford_config.json').read_text(encoding='utf-8'))
ap=argparse.ArgumentParser();ap.add_argument('--paginas',type=int,default=2);args=ap.parse_args()
target=OUT/f'clima-oxford-caras-1-{args.paginas}-negro-15pt-ajuste-impresion.pdf'
c=canvas.Canvas(str(target),pagesize=A4,pageCompression=1)
c.setTitle('Clima - Oxford A4 - cara y dorso - 15 pt');w=OxfordWriter(c,15,True,71)
raw=(R/'texto-clima-oxford.txt').read_text(encoding='utf-8').strip();blocks=[]
for para in raw.split('\n\n'):
    ls=para.splitlines()
    if ls[0].isdigit():blocks.append(('numero',ls[0]));ls=ls[1:]
    blocks.append(('parrafo',' '.join(ls)))
top=22;bottom=287;step=5;space=5
def limits(page,base):
    side=cfg['caras_impares' if page%2 else 'caras_pares']
    left=side['inicio_x_mm'];right=side['limite_derecho_mm'];extra=cfg['tolerancia_final_palabra_mm']
    foot=cfg['esquinas_inferiores'];protected=base>=foot['desde_y_mm']
    if protected:
        left=max(left,foot['inicio_x_mm']);right=min(right,foot['limite_impar_mm' if page%2 else 'limite_par_mm']);extra=0
    return left*mm,right*mm,(right+extra)*mm,protected
page=1;base=None;prev=None;placed=[];lines=[];done=False
def offset_x(page):
    return cfg.get('desplazamiento_impresion_x_mm',{}).get('impares' if page%2 else 'pares',0)
c.translate(offset_x(page)*mm,0)
for bi,(kind,text) in enumerate(blocks):
    words=[]
    for token in text.split():
        bits=w.word(token);wi=w.width(bits)
        words.append((token,bits,wi))
    index=0
    while index<len(words):
        new_page=base is None
        if new_page:base=27
        left,right,hardright,protected=limits(page,base)
        row=[];width=0;end=index
        while end<len(words):
            token,bits,wi=words[end];prospective=width+(space if row else 0)+wi
            if row and prospective>hardright-left:break
            assert prospective<=hardright-left,'Una palabra supera el ancho útil'
            row.append(words[end]);width=prospective;end+=1
        bits=[b for token,bs,wi in row for b in bs]
        asc=max(b[5] for b in bits)/mm;desc=max(0,max((b[2][3]-b[2][1])*b[3]-b[5] for b in bits)/mm)
        # Y=22 es el borde superior de celda, no una base que cortaría letras.
        # La tinta empieza dentro de la primera fila, incluso con ascendentes.
        first=top+step*max(1,math.ceil(asc/step))
        if new_page:base=first
        reserve=12 if kind=='numero' else desc
        if base+max(reserve,desc)>bottom:
            if page==args.paginas:done=True;break
            c.showPage();page+=1;c.translate(offset_x(page)*mm,0);base=None;prev=None
            continue
        assert base-asc>=top-1e-6 and base+desc<=bottom+1e-6
        assert abs((base-top)/step-round((base-top)/step))<1e-6
        if prev:assert prev['base']+prev['desc']<=base-asc+.05
        x=left
        for token,bs,wi in row:
            w.draw(bs,x,A4[1]-base*mm)
            placed.append({'texto':token,'pagina':page,'bloque':bi,'x_mm':x/mm,'base_mm':base,'ancho_mm':wi/mm});x+=wi+space
        assert x-space<=hardright+.001
        if protected:assert x-space<=right+.001 and left/mm>=25-.00001
        lines.append({'pagina':page,'bloque':bi,'tipo':kind,'base_mm':base,'ascenso_mm':asc,'descenso_mm':desc,'inicio_x_mm':left/mm,'fin_x_mm':(x-space)/mm,'limite_normal_mm':right/mm,'limite_absoluto_mm':hardright/mm,'proteccion_esquinas':protected,'extension_final_mm':max(0,(x-space-right)/mm)})
        prev={'base':base,'desc':desc}
        index=end
        if index<len(words):base+=10
    if done:break
    next_number=bi+1<len(blocks) and blocks[bi+1][0]=='numero'
    base+=15 if next_number else 10
c.save()
tokens=[r['texto'] for r in placed];assert tokens==raw.split()[:len(tokens)]
reader=PdfReader(target);assert len(reader.pages)==args.paginas
for pg in reader.pages:
    assert not list(pg.images)
    assert abs(float(pg.mediabox.width)-A4[0])<.01 and abs(float(pg.mediabox.height)-A4[1])<.01
for a,b in zip(lines,lines[1:]):
    if a['pagina']==b['pagina']:
        assert b['base_mm']-a['base_mm']==(15 if b['tipo']=='numero' and a['bloque']!=b['bloque'] else 10)
report={'paginas':page,'palabras':len(tokens),'continuidad_texto_verificada':True,'sin_imagenes':True,'tamano_pt':15,'tinta':'negra','configuracion':cfg,'origen_cuadricula_y_mm':22,'primera_base_por_pagina':{p:next(l['base_mm'] for l in lines if l['pagina']==p) for p in range(1,page+1)},'calibracion_fisica_verificada':False,'lineas':lines,'colocaciones':placed,'proxima_palabra':raw.split()[len(tokens)] if len(tokens)<len(raw.split()) else None,'bytes':target.stat().st_size}
target.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print({k:v for k,v in report.items() if k not in ['lineas','colocaciones','configuracion']})
