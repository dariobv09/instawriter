"""Texto completo con muestras reales; em nominal 12 pt, PDF A4 a 300 ppp."""
import json, unicodedata
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps
import numpy as np
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader

R=Path(__file__).resolve().parent
if (R/'fichas_v2/biblioteca.json').exists() and '--legacy' not in sys.argv:
    from componer_vectorial import compose
    compose(float(sys.argv[1]) if len(sys.argv)>1 else 12)
    raise SystemExit(0)
# Reutilizar únicamente las funciones, sin ejecutar el ejemplo anterior.
exec((R/'componer_ejemplo_negro.py').read_text(encoding='utf-8').split('\nbank={')[0])
DEST=R.parent/'output/pdf';DEST.mkdir(parents=True,exist_ok=True)
ASSETS=R/'recortes_ia';ASSETS.mkdir(exist_ok=True)
SIZE=float(sys.argv[1]) if len(sys.argv)>1 else 12
TAG=f"{SIZE:g}pt"
DPI=300; PX=DPI/72; EM=SIZE*PX; XH=EM*.54
glyphs.update({'A':'d020','O':'d018','x':'s026-c03','g':'s058-c02',',':'d007','(':'d008',')':'d009'})
direct={
 'I':(4,[134,665,164,710],[]),
 'P':(11,[79,495,121,548],[[0,0,3,53],[0,0,42,5],[39,0,42,53],[17,28,42,53]]),
 'U':(5,[597,105,624,152],[]),
 'S':(4,[391,30,414,75],[]),
 'T':(9,[672,625,700,667],[[16,22,28,42],[0,20,7,42]]),
 'F':(2,[59,42,90,94],[[19,24,31,52]]),
}
cache={}; sources_used={}
def largest_component(im):
    a=np.array(im.getchannel('A'));seen=set();groups=[]
    for y,x in zip(*np.where(a>0)):
        if (y,x) in seen:continue
        stack=[(y,x)];seen.add((y,x));group=[]
        while stack:
            yy,xx=stack.pop();group.append((yy,xx))
            for dy,dx in [(0,1),(0,-1),(1,0),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)]:
                p=(yy+dy,xx+dx)
                if 0<=p[0]<a.shape[0] and 0<=p[1]<a.shape[1] and a[p] and p not in seen:seen.add(p);stack.append(p)
        groups.append(group)
    clean=np.zeros_like(a)
    for p in max(groups,key=len):clean[p]=a[p]
    im.putalpha(Image.fromarray(clean));return im
def get(ch):
    if ch in cache:return cache[ch]
    if ch in direct:
        n,box,erases=direct[ch]
        im=crop(n,box,'IA '+ch)
        # Rectángulos de limpieza relativos al recorte original.
        src=Image.open(R/sources[n]['ruta']).convert('RGB')
        im=ink_layer(src)[0].crop(box); a=np.array(im.getchannel('A'));a[a<110]=0
        for x1,y1,x2,y2 in erases:a[y1:y2,x1:x2]=0
        im.putalpha(Image.fromarray(a));im=trim(im,True)
        sources_used[ch]={'foto':n,'caja_px':box}
    else:
        im=load(glyphs[ch]);im=trim(im,True)
        sources_used[ch]={'muestra':glyphs[ch]}
    if ch in 'APUTFSO':im=largest_component(im)
    im=im.crop(im.getchannel('A').getbbox())
    # Anchura natural del trazo; una escala por categoría de letra.
    ratio=1.65 if ch in 'bdhl' else 1.55 if ch in 'it' else 1.85 if ch in 'fpqg' else 1.65 if ch.isupper() or ch in '()' else .24 if ch=='.' else .40 if ch==',' else 1
    im=resize(im,XH*ratio/im.height)
    base=im.height-round(XH*.65 if ch in 'pqg' else XH*.35 if ch=='f' else XH*.22 if ch==',' else 0)
    cache[ch]=(im,base)
    im.save(ASSETS/(f'U{ord(ch):04X}.png'))
    return cache[ch]

accent=crop(1,[786,646,798,662],'acento agudo de máis')
accent=accent.crop(accent.getchannel('A').getbbox());accent=resize(accent,(XH*.31)/accent.width)
# Tilde auténtica de «montañosas», separada del cuerpo de la letra.
tilde=crop(7,[792,166,811,176],'tilde IA');tilde=resize(tilde,(XH*.50)/tilde.width)

def letter(ch):
    parts=unicodedata.normalize('NFD',ch)
    im,base=get(parts[0]);im=im.copy()
    if len(parts)>1:
        mark=tilde if parts[1]=='\u0303' else accent
        # La í conserva el acento en lugar del punto.
        if parts[0]=='i':
            a=np.array(im.getchannel('A'));a[:round(im.height*.32),:]=0;im.putalpha(Image.fromarray(a))
        pad=mark.height+round(PX*.6)
        decorated=Image.new('RGBA',(max(im.width,mark.width+4),im.height+pad))
        decorated.alpha_composite(im,(0,pad));decorated.alpha_composite(mark,(max(0,(im.width-mark.width)//2),0))
        im=decorated;base+=pad
    return im,base

def makeword(text):
    bits=[letter(ch) for ch in text]
    above=max(b for im,b in bits);below=max(im.height-b for im,b in bits)
    gap=round(PX*.22);width=sum(im.width for im,b in bits)+gap*(len(bits)-1)
    out=Image.new('RGBA',(width+12,above+below+12));x=6
    for im,b in bits:
        out.alpha_composite(im,(x,6+above-b));x+=im.width+gap
    return out,above+6

text=(R/'texto-ia.txt').read_text(encoding='utf-8').strip()
tokens=text.split();assert not (set(unicodedata.normalize('NFD',text))-set(glyphs)-set(direct)-set(' \n\u0301\u0303'))
W,H=map(lambda v:round(v*PX),A4);margin=round(48*PX);leading=round(SIZE*1.75*PX);space=round(SIZE/3*PX)
pages=[];placements=[];page=Image.new('RGB',(W,H),'white');x=margin;y=margin+round(SIZE*1.17*PX);line=0
for pi,para in enumerate(text.split('\n\n')):
    for token in para.split():
        im,base=makeword(token)
        if x+im.width>W-margin:x=margin;y+=leading;line+=1
        if y+im.height-base>H-margin:
            pages.append(page);page=Image.new('RGB',(W,H),'white');x=margin;y=margin+round(SIZE*1.17*PX)
        ink=Image.new('RGB',im.size,(28,46,143))
        page.paste(ink,(x,y-base),im.getchannel('A'))
        placements.append({'texto':token,'pagina':len(pages)+1,'caja':[x,y-base,im.width,im.height]})
        assert x>=margin and y-base>=0 and x+im.width<=W-margin
        x+=im.width-12+space
    x=margin;y+=leading+round(9*PX);line+=1
pages.append(page)
pdf=DEST/f'intelixencia-artificial-letra-{TAG}.pdf';c=canvas.Canvas(str(pdf),pagesize=A4)
c.setTitle(f'Intelixencia artificial — letra manuscrita, {SIZE:g} pt')
for i,page in enumerate(pages):
    png=DEST/f'intelixencia-artificial-letra-{TAG}-{i+1}.png';page.save(png,dpi=(DPI,DPI))
    c.drawImage(ImageReader(page),0,0,width=A4[0],height=A4[1]);c.showPage()
c.save()
assert [p['texto'] for p in placements]==tokens
(DEST/f'intelixencia-artificial-procedencia-{TAG}.json').write_text(json.dumps({'tamano_nominal_pt':SIZE,'altura_x_pt':SIZE*.54,'resolucion_ppp':DPI,'paginas':len(pages),'fuentes':sources_used,'colocaciones':placements},ensure_ascii=False,indent=2),encoding='utf-8')
sheet=Image.new('RGB',(900,((len(cache)+8)//9)*110),'white');d=ImageDraw.Draw(sheet)
for j,(ch,(im,b)) in enumerate(cache.items()):
    x=j%9*100;y=j//9*110;d.text((x,y),ch,fill='black');im=im.copy();im.thumbnail((90,75));sheet.paste(im,(x,y+25),im)
sheet.save(ASSETS/'revision.png')
print(pdf,len(pages),'páginas;',len(tokens),'palabras')
