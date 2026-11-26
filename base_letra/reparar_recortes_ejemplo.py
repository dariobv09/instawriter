"""Reextracción de las muestras del ejemplo con margen y revisión por componente."""
import json
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont,ImageOps
from construir_base import ink_layer

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'recortes_corregidos';OUT.mkdir(exist_ok=True)
records={v['id']:v for v in map(json.loads,(ROOT/'muestras.jsonl').read_text(encoding='utf-8').splitlines())}
sources={v['foto']:v for v in json.loads((ROOT/'fuentes.json').read_text(encoding='utf-8')) if 'ruta'in v}
used=json.loads((ROOT.parent/'output/caligrafia/galicia-cinco-lineas-procedencia.json').read_text(encoding='utf-8'))['fuentes']
for ident in ['s087-c03']:
    rec=records[ident];used.append({'id':ident,'foto':rec['foto'],'caja_px':rec['caja_px']})
used.append({'id':'a-aislada-foto03','foto':3,'caja_px':[255,1020,306,1064]})

def components(alpha):
    seen=np.zeros(alpha.shape,bool);items=[]
    for yy,xx in zip(*np.where(alpha>0)):
        if seen[yy,xx]:continue
        stack=[(yy,xx)];seen[yy,xx]=True;coords=[]
        while stack:
            y,x=stack.pop();coords.append((y,x))
            for dy,dx in [(0,1),(0,-1),(1,0),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)]:
                ny,nx=y+dy,x+dx
                if 0<=ny<alpha.shape[0] and 0<=nx<alpha.shape[1] and alpha[ny,nx] and not seen[ny,nx]:
                    seen[ny,nx]=True;stack.append((ny,nx))
        ys,xs=zip(*coords)
        items.append({'area':len(coords),'box':list(map(int,[min(xs),min(ys),max(xs)+1,max(ys)+1])),'coords':coords})
    return sorted(items,key=lambda c:-c['area'])

layers={};originals={};entries=[];seen=set()
decisions=json.loads((ROOT/'revision_recortes.json').read_text(encoding='utf-8')) if (ROOT/'revision_recortes.json').exists() else {}
for item in used:
    key=item.get('id',item.get('texto'))
    if key in seen:continue
    seen.add(key);n=item['foto'];originalbox=item['caja_px']
    if n not in layers:
        originals[n]=Image.open(ROOT/sources[n]['ruta']).convert('RGB')
        layers[n]=ink_layer(originals[n])[0]
    isglyph='-c' in key or key=='N de No'
    x1,y1,x2,y2=originalbox
    extra_x=0 if isglyph else 5
    box=[max(0,x1-extra_x),max(0,y1-20),min(layers[n].width,x2+extra_x),min(layers[n].height,y2+20)]
    spec=decisions.get(key,{})
    if 'box' in spec:box=spec['box']
    im=layers[n].crop(box);alpha=np.array(im.getchannel('A'));alpha[alpha<110]=0
    # Máscaras manuales solo borran tinta ajena, nunca añaden trazos.
    for erase in spec.get('borrar',[]):
        ex1,ey1,ex2,ey2=erase;alpha[ey1:ey2,ex1:ex2]=0
    comps=components(alpha)
    selected=spec.get('conservar')
    if selected is None:
        selected=[i for i,c in enumerate(comps) if c['area']>=max(5,comps[0]['area']*.015)] if comps else []
    clean=np.zeros_like(alpha)
    for i in selected:
        if i>=len(comps):raise ValueError((key,i,len(comps)))
        for y,x in comps[i]['coords']:clean[y,x]=alpha[y,x]
    im.putalpha(Image.fromarray(clean));bbox=im.getchannel('A').getbbox()
    if not bbox:raise ValueError(key)
    im=ImageOps.expand(im.crop(bbox),border=6,fill=(0,0,0,0))
    filename=f'{len(entries):02d}.png';im.save(OUT/filename)
    entry={'key':key,'foto':n,'originalbox':originalbox,'box':box,'ruta':filename,'componentes':[{'area':c['area'],'box':c['box']} for c in comps],
           'conservar':selected,'estado':'revisado' if key in decisions else 'pendiente'}
    entries.append(entry)
    # Inspección ampliada: foto original y todos los componentes numerados.
    raw=originals[n].crop(box).resize((imsize:=max(1,(box[2]-box[0])*3),(box[3]-box[1])*3))
    display=Image.new('RGB',raw.size,'white');ink=layers[n].crop(box).copy();ink.putalpha(Image.fromarray(alpha));ink=ink.resize(raw.size)
    display.paste(ink,(0,0),ink)
    d=ImageDraw.Draw(display)
    for i,c in enumerate(comps):
        if c['area']<3:continue
        a,b,cx,dy=c['box'];d.rectangle((a*3,b*3,cx*3,dy*3),outline='red');d.text((a*3,b*3),str(i),fill='red')
    panel=Image.new('RGB',(max(raw.width,display.width),raw.height+display.height+35),'white')
    ImageDraw.Draw(panel).text((5,5),key,fill='black');panel.paste(raw,(0,30));panel.paste(display,(0,30+raw.height))
    panel.save(OUT/f'{len(entries)-1:02d}-revision.png')
(OUT/'indice.json').write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf-8')
print([(i,e['key'],e['conservar']) for i,e in enumerate(entries)])
# Hojas de contacto solo para localización; la aprobación usa ampliaciones.
for p,start in enumerate(range(0,len(entries),12)):
    sheet=Image.new('RGB',(1600,1200),'white');d=ImageDraw.Draw(sheet)
    for j,e in enumerate(entries[start:start+12]):
        n=e['foto'];raw=originals[n].crop(e['box']);raw.thumbnail((380,120))
        x=j%4*400;y=j//4*400;d.text((x+3,y+3),str(start+j)+' '+e['key'],fill='black');sheet.paste(raw,(x,y+25))
        im=Image.open(OUT/e['ruta']);im.thumbnail((380,170));sheet.paste(im,(x,y+170),im)
    sheet.save(OUT/f'hoja-{p}.jpg')
