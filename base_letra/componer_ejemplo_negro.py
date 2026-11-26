"""Ejemplo por composición de recortes reales. No genera trazos ni usa fuentes."""
import json,sys
from pathlib import Path
import numpy as np
from PIL import Image
from construir_base import ink_layer

R=Path(__file__).resolve().parent
OUT=R.parent/'output'/'caligrafia';OUT.mkdir(parents=True,exist_ok=True)
records={v['id']:v for v in map(json.loads,(R/'muestras.jsonl').read_text(encoding='utf-8').splitlines())}
sources={v['foto']:v for v in json.loads((R/'fuentes.json').read_text(encoding='utf-8')) if 'ruta'in v}
layers={};used=[]
H=40
REPAIRED=R/'recortes_corregidos'
repairs={v['key']:v for v in json.loads((REPAIRED/'indice.json').read_text(encoding='utf-8'))} if (REPAIRED/'indice.json').exists() else {}

def repaired(key):
    if key not in repairs:return None
    r=repairs[key]
    used.append({'clave':key,'foto':r['foto'],'caja_px':r['box'],'componentes_conservados':r['conservar'],
                 'recorte_corregido':str((REPAIRED/r['ruta']).relative_to(R))})
    return Image.open(REPAIRED/r['ruta']).convert('RGBA')

def trim(im,glyph=False):
    a=np.array(im.getchannel('A'));a[a<110]=0
    seen=np.zeros(a.shape,bool);components=[]
    for yy,xx in zip(*np.where(a>0)):
        if seen[yy,xx]:continue
        stack=[(yy,xx)];seen[yy,xx]=True;pixels=[]
        while stack:
            y,x=stack.pop();pixels.append((y,x))
            for dy,dx in [(0,1),(0,-1),(1,0),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)]:
                ny,nx=y+dy,x+dx
                if 0<=ny<a.shape[0] and 0<=nx<a.shape[1] and a[ny,nx] and not seen[ny,nx]:seen[ny,nx]=True;stack.append((ny,nx))
        components.append(pixels)
    if components:
        largest=max(len(c) for c in components)
        for comp in components:
            ys,xs=zip(*comp);w=max(xs)-min(xs)+1;h=max(ys)-min(ys)+1
            bad=len(comp)<3 or (max(w,h)/max(1,min(w,h))>18 and len(comp)<90)
            if glyph and len(comp)<largest*.08:bad=True
            if bad:
                for y,x in comp:a[y,x]=0
    im=im.copy();im.putalpha(Image.fromarray(a))
    bbox=im.getchannel('A').getbbox()
    if not bbox:raise ValueError('Recorte vacío')
    return im.crop(bbox)

def load(ident):
    fixed=repaired(ident)
    if fixed is not None:return fixed
    rec=records[ident];used.append({'id':ident,'foto':rec['foto'],'caja_px':rec['caja_px']})
    return trim(Image.open(R/rec['tinta']).convert('RGBA'))

def crop(n,box,label):
    fixed=repaired(label)
    if fixed is not None:return fixed
    if n not in layers:layers[n]=ink_layer(Image.open(R/sources[n]['ruta']).convert('RGB'))[0]
    used.append({'texto':label,'foto':n,'caja_px':box,'seleccion':'manual_para_ejemplo'})
    return trim(layers[n].crop(box))

def resize(im,scale):
    return im.resize((max(1,round(im.width*scale)),max(1,round(im.height*scale))),Image.Resampling.LANCZOS)

def metrics(im):
    a=np.asarray(im.getchannel('A'))/255
    rows=a.sum(axis=1)
    # Banda del cuerpo: filas con suficiente tinta, ignorando ascendentes aisladas.
    active=rows>rows.max()*.40
    runs=[];start=None
    for i,v in enumerate(list(active)+[False]):
        if v and start is None:start=i
        if not v and start is not None:runs.append((start,i));start=None
    top,bottom=max(runs,key=lambda p:p[1]-p[0])
    return max(5,bottom-top),bottom

def word(im,body=None,baseline=None):
    return im,im.height

glyphs={
'G':'s071-c00','a':'a-aislada-foto03','b':'s048-c02','c':'s086-c00','d':'s043-c00',
'e':'s039-c00','f':'s042-c01','h':'s084-c00','i':'s084-c02','l':'s001-c01',
'm':'s086-c03','n':'s085-c01','o':'s008-c01','p':'s030-c00','q':'s081-c00',
'r':'s008-c02','s':'s087-c03','t':'s007-c02','u':'s085-c00','v':'s069-c00',
'z':'s083-c04','.':'s088-c04'}

def assembled(text):
    bits=[]
    for ch in text:
        if ch=='N':im=crop(4,[151,172,180,228],'N de No')
        else:im=load(glyphs[ch])
        # Los recortes revisados conservan todos sus componentes legítimos.
        # No recortar otra vez por cantidad de tinta ni por tamaño relativo.
        inkbox=im.getchannel('A').getbbox()
        # Para espaciar se mide solo la tinta. El margen se añade alrededor
        # de la palabra compuesta, sin contabilizarlo como espacio entre letras.
        im=im.crop(inkbox)
        inkbox=im.getchannel('A').getbbox()
        ratio=1.85 if ch in 'lh' else 1.55 if ch in 'it' else 1.7 if ch.isupper() else 2.1 if ch in 'fpq' else .20 if ch=='.' else 1.0
        scale=H*ratio/(inkbox[3]-inkbox[1])
        im=resize(im,scale)
        base=round(inkbox[3]*scale-(H*.55 if ch in 'pq' else 0))
        bits.append((im,base))
    baseline=8+max(b for _,b in bits);bottom=max(i.height-b for i,b in bits)
    width=16+sum(i.width for i,_ in bits)+max(0,len(bits)-1)*2
    out=Image.new('RGBA',(width,baseline+bottom+8))
    x=8
    for im,base in bits:out.alpha_composite(im,(x,baseline-base));x+=im.width+2
    return out,baseline

def acute(pair,fraction):
    im,base=pair
    accent=crop(1,[786,646,798,662],'acento agudo de máis')
    accent=accent.crop(accent.getchannel('A').getbbox())
    accent=resize(accent,14/accent.width)
    pad=22;out=Image.new('RGBA',(im.width,im.height+pad));out.alpha_composite(im,(0,pad))
    out.alpha_composite(accent,(round(im.width*fraction),max(0,base+pad-H-21)))
    return out,base+pad

bank={
'Galicia':assembled('Galicia'),
'ten':assembled('ten'),
'un':word(load('s085')),
'clima':word(load('s086')),
'oceánico':assembled('oceanico'),
'e':assembled('e'),
'húmido':word(load('s009')),
'As':word(load('f05-l088-w00')),
'temperaturas':word(load('f01-l003-w01')),
'son':assembled('son'),
'suaves':assembled('suaves'),
'pola':word(load('f03-l049-w05')),
'influencia':word(crop(4,[1240,435,1394,480],'influencia')),
'do':word(load('f01-l008-w01')),
'mar':word(load('f01-l001-w11')),
'choivas':word(load('f02-l020-w06')),
'abondosas':word(crop(9,[350,490,530,550],'abondosas')),
'en':word(load('s082')),
'moitos':assembled('moitos'),
'meses':assembled('meses'),
'No':word(load('f04-l055-w00')),
'verán':word(load('f05-l081-w03')),
'chove':word(load('f02-l020-w10')),
'menos':word(crop(7,[847,441,948,489],'menos')),
'que':word(load('s002')),
'no':word(load('f02-l013-w02')),
'inverno':word(crop(3,[1127,862,1252,919],'inverno')),
'Nas':assembled('Nas'),
'interior':word(load('s019')),
'montañas':word(crop(6,[631,1386,822,1469],'montañas')),
'vai':assembled('vai'),
'máis':word(load('s087')),
'frío':word(load('f02-l018-w10')),
'na':assembled('na'),
'costa':word(load('f01-l008-w11')),
'.':assembled('.'),
}
assembled_tokens={'Galicia','e','moitos','Nas','vai','na','.','ten','oceánico','son','suaves','meses'}
for token,(im,base) in list(bank.items()):
    if token in assembled_tokens:continue
    a=np.asarray(im.getchannel('A'),dtype=float)
    mass=a.sum(axis=1);cum=np.cumsum(mass)/mass.sum()
    q=lambda p:int(np.searchsorted(cum,p))
    # El tamaño lo determina la tinta del cuerpo, no los restos de cuadrícula.
    lo,hi=q(.15),q(.85)
    scale=30/max(5,hi-lo)
    base=q(.84 if any(c in 'gpqjy' for c in token) else .97)
    # Los cuantiles sirven para medir, nunca para cortar ascendentes o colas.
    im=resize(im,scale);base=round(base*scale)
    bank[token]=(im,base)
bank['oceánico']=acute(bank['oceánico'],.49)
bank['húmido']=acute(bank['húmido'],.26)
im,base=bank['frío'];bank['frío']=(resize(im,1.4),round(base*1.4))
lines=[
'Galicia ten un clima oceánico e húmido .',
'As temperaturas son suaves pola influencia do mar .',
'As choivas son abondosas en moitos meses .',
'No verán chove menos que no inverno .',
'No interior vai máis frío que na costa .',
]
gap=26
widths=[sum(bank[t][0].width for t in line.split())+gap*(len(line.split())-2)+8 for line in lines]
width=max(widths)+160;height=5*170+100
out=Image.new('RGBA',(width,height),'black');placements=[]
for j,line in enumerate(lines):
    x=80;baseline=150+j*170
    for token in line.split():
        im,base=bank[token]
        if token=='.':x-=gap-8
        light=Image.new('RGBA',im.size,(240,241,245,0));light.putalpha(im.getchannel('A'))
        y=baseline-base;assert y>=0 and y+im.height<=height
        out.alpha_composite(light,(x,y));placements.append({'linea':j+1,'texto':token,'caja_salida':[x,y,im.width,im.height]})
        x+=im.width+gap
    assert x-gap<=width-60
out.convert('RGB').save(OUT/'galicia-cinco-lineas-negro.png')
paper=Image.new('RGB',out.size,'white')
rgb=np.asarray(out.convert('RGB'),dtype=float)
alpha=np.clip(rgb.max(axis=2)/245,0,1)[...,None]
blue=np.array([28,46,143],dtype=float)
Image.fromarray(np.rint(255*(1-alpha)+blue*alpha).astype('uint8')).save(OUT/'galicia-cinco-lineas-blanco-azul-v3.png')
(OUT/'galicia-cinco-lineas.txt').write_text('\n'.join(l.replace(' .','.') for l in lines)+'\n',encoding='utf-8')
(OUT/'galicia-cinco-lineas-procedencia-v3.json').write_text(json.dumps({'metodo':'Composición de recortes reales revisados, reextraídos con margen y selección explícita de componentes. El tamaño no recorta la tinta.','fuentes':used,'colocaciones':placements},ensure_ascii=False,indent=2),encoding='utf-8')
print(OUT/'galicia-cinco-lineas-negro.png')
