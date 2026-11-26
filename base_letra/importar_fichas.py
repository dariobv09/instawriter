"""Importa fotos de LETRA-V2 sin redibujar letras. Conserva originales y curvas."""
import json, shutil, hashlib, sqlite3, html
from pathlib import Path
import numpy as np
from PIL import Image,ImageFilter,ImageDraw
R=Path(__file__).resolve().parent;D=R/'fichas_v2'
for sub in ['fuentes','muestras','revision','fragmentos']:(D/sub).mkdir(parents=True,exist_ok=True)
FILES=['1c3127b3-c4e4-4eab-940c-2b7450997780','fe069635-e2fc-4cef-906b-ad3c126209c4','5c677568-2345-4679-bf83-2123321eedff','c3c66188-1139-48a8-a34c-ce42d2957b72','fe9c3bcb-8e43-42c0-b263-651abf50a092']
# Esquinas de las tablas en la foto: arriba izquierda/derecha, abajo izquierda/derecha.
TABLES={1:[[(356,480),(740,483),(336,1466),(730,1472)],[(879,483),(1263,482),(877,1402),(1285,1409)]],
2:[[(194,418),(637,406),(201,1554),(656,1550)],[(803,394),(1267,367),(823,1478),(1298,1467)]],
3:[[(221,448),(672,435),(237,1662),(695,1660)],[(837,427),(1294,406),(861,1660),(1330,1660)]]}
CHARS={1:list('abcdefghijklmnñopqrstuvwxyzáéíóúü'),2:list('ABCDEFGHIJKLMNÑOPQRSTUVWXYZÁÉÍÓÚÜ'),3:list('0123456789.,;:¿?¡!()[]+-=/%')+['«','»','"',"'",'@','#','&','*','_']}
sources=[];images={}
for i,name in enumerate(FILES,1):
    src=Path('C:/Users/DAROBA~1/AppData/Local/Temp')/f'codex-clipboard-{name}.png';dest=D/'fuentes'/f'ficha-{i}.png'
    if not dest.exists():shutil.copy2(src,dest)
    images[i]=Image.open(dest).convert('RGB');sources.append({'ficha':i,'ruta':str(dest.relative_to(D)),'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()})

def comps(a):
    visited=np.zeros(a.shape,bool);out=[]
    for y,x in zip(*np.where(a)):
        if visited[y,x]:continue
        q=[(y,x)];visited[y,x]=True;pts=[]
        while q:
            yy,xx=q.pop();pts.append((yy,xx))
            for dy,dx in [(0,1),(0,-1),(1,0),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)]:
                ny,nx=yy+dy,xx+dx
                if 0<=ny<a.shape[0] and 0<=nx<a.shape[1] and a[ny,nx] and not visited[ny,nx]:visited[ny,nx]=True;q.append((ny,nx))
        out.append(pts)
    return sorted(out,key=len,reverse=True)

def clean(im,glyph=False):
    gray=im.convert('L');g=np.array(gray,dtype=float)
    bg=float(np.percentile(g,75));contrast=bg-g
    mask=contrast>max(45,bg*.29)
    parts=comps(mask);kept=np.zeros(mask.shape,bool)
    if not parts:return Image.new('L',im.size),[]
    my,mx=zip(*parts[0]);top,bottom=min(my),max(my);tolerance=max(13,(bottom-top)*.85)
    for pts in parts:
        if len(pts)<max(2,len(parts[0])*.025):continue
        yy,xx=zip(*pts)
        if glyph and (max(yy)<top-tolerance or min(yy)>bottom+tolerance):continue
        # Las guías son claras, pero se excluyen trazos finos pegados al borde.
        if (min(xx)<2 or max(xx)>im.width-3) and len(pts)<len(parts[0])*.2:continue
        for y,x in pts:kept[y,x]=True
    # Valores continuos: no binarizar el PNG maestro.
    neighborhood=Image.fromarray((kept*255).astype('uint8')).filter(ImageFilter.MaxFilter(3))
    a=np.clip((contrast-30)/max(45,bg-65),0,1)*np.array(neighborhood)/255
    return Image.fromarray(np.uint8(a*255)),parts

def simplify(pts,eps=1.3):
    if len(pts)<3:return pts
    a=np.asarray(pts[0]);b=np.asarray(pts[-1]);v=b-a;arr=np.asarray(pts);norm=np.linalg.norm(v)
    dist=np.linalg.norm(arr-a,axis=1) if norm==0 else np.abs(v[0]*(a[1]-arr[:,1])-(a[0]-arr[:,0])*v[1])/norm
    idx=int(np.argmax(dist))
    if dist[idx]<=eps:return [pts[0],pts[-1]]
    return simplify(pts[:idx+1],eps)[:-1]+simplify(pts[idx:],eps)

def contours(mask):
    b=np.pad(mask,1);edges={}
    def edge(a,z):edges.setdefault(a,[]).append(z)
    for y,x in zip(*np.where(b)):
        if not b[y-1,x]:edge((x,y),(x+1,y))
        if not b[y,x+1]:edge((x+1,y),(x+1,y+1))
        if not b[y+1,x]:edge((x+1,y+1),(x,y+1))
        if not b[y,x-1]:edge((x,y+1),(x,y))
    paths=[]
    while edges:
        start=next(iter(edges));p=start;points=[];direction=None
        while p in edges:
            points.append((p[0]-1,p[1]-1));options=edges[p]
            if direction is None:q=options[0]
            else:
                dx,dy=direction;priority=[(-dy,dx),(dx,dy),(dy,-dx),(-dx,-dy)]
                q=min(options,key=lambda z:priority.index((z[0]-p[0],z[1]-p[1])))
            options.remove(q)
            if not options:del edges[p]
            direction=(q[0]-p[0],q[1]-p[1]);p=q
            if p==start:break
        if p!=start:raise ValueError('Contorno abierto')
        if len(points)<8:continue
        k=len(points)//2;simple=simplify(points[:k+1])[:-1]+simplify(points[k:]+[points[0]])[:-1]
        if len(simple)>=3:paths.append([[x/8,y/8] for x,y in simple])
    return paths

def svgpath(paths):
    out=[]
    for p in paths:
        prev=p[-1];start=[(prev[0]+p[0][0])/2,(prev[1]+p[0][1])/2];out.append(f'M {start[0]:.3f} {start[1]:.3f}')
        for j,pt in enumerate(p):
            nxt=p[(j+1)%len(p)];end=[(pt[0]+nxt[0])/2,(pt[1]+nxt[1])/2]
            out.append(f'Q {pt[0]:.3f} {pt[1]:.3f} {end[0]:.3f} {end[1]:.3f}')
        out.append('Z')
    return ' '.join(out)

records=[]
def sample(page,ch,var,box,kind='caracter'):
    ident=f'f{page}-{ord(ch):04x}-{var}' if kind=='caracter' else f'fragmento-{page}-{var}'
    im=images[page].crop(tuple(map(int,box)));a,parts=clean(im,kind=='caracter');bb=a.point(lambda x:255 if x>90 else 0).getbbox()
    if not bb:return
    # Margen real sin tinta; conserva puntos, acentos y colas.
    x1,y1,x2,y2=bb;x1=max(0,x1-3);y1=max(0,y1-3);x2=min(a.width,x2+3);y2=min(a.height,y2+3)
    a=a.crop((x1,y1,x2,y2));im.save(D/'muestras'/f'{ident}-original.png');a.save(D/'muestras'/f'{ident}-alpha.png')
    rgba=Image.new('RGBA',a.size,(28,46,143,0));rgba.putalpha(a);rgba.save(D/'muestras'/f'{ident}.png')
    hi=a.resize((a.width*8,a.height*8),Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(1.5))
    normal=np.array(hi)>90
    subtle=Image.blend(hi,hi.filter(ImageFilter.MinFilter(3)),.35)
    thin=np.array(subtle)>95
    paths=contours(thin);normalpaths=contours(normal)
    rec={'id':ident,'tipo':kind,'texto':ch,'variante':var,'ficha':page,'caja_foto':list(map(int,box)),'recorte_interior':[x1,y1,x2,y2],
         'width':a.width,'height':a.height,'paths':paths,'paths_original':normalpaths,'tinta':f'muestras/{ident}.png',
         'reduccion_area':round(1-thin.sum()/max(1,normal.sum()),4),'habilitada':True}
    if (page==2 and ch=='Í') or (page==3 and ch=='&'):
        rec['habilitada']=False;rec['nota']='La muestra no coincide inequívocamente con el carácter: conservar sin usar automáticamente.'
    records.append(rec)
    (D/'muestras'/f'{ident}.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {a.width} {a.height}"><path fill="#1c2e8f" fill-rule="evenodd" d="{svgpath(paths)}"/></svg>',encoding='utf-8')

for page in [1,2,3]:
    chars=CHARS[page]
    for idx,ch in enumerate(chars):
        col=idx%2;row=idx//2;nrows=len(chars[col::2]);tl,tr,bl,br=map(np.array,TABLES[page][col])
        for v in range(4):
            def point(u,t):return (1-t)*((1-u)*tl+u*tr)+t*((1-u)*bl+u*br)
            # Ligeramente dentro de las casillas, sin líneas de borde.
            corners=[point((v+.07)/4,(row-.08)/nrows),point((v+.93)/4,(row+.94)/nrows)]
            box=[corners[0][0],corners[0][1],corners[1][0],corners[1][1]]
            sample(page,ch,v+1,box)

# P, E e I adicionales: posiciones reales, no suponer que se copiaron centradas.
for row,ch in enumerate('PEI'):
    centers=[[322,478,632,795,940,1103,1256],[328,484,634,778,917,1110,1255],[348,496,641,768,957,1099,1260]][row]
    ys=[[472,476,476,470,467,459,451],[614,615,612,610,607,603,599],[755,751,750,750,748,744,742]][row]
    for v,(x,y) in enumerate(zip(centers,ys)):sample(5,ch,v+5,[x-26,y-29,x+27,y+25])

# Fragmentos completos: se guardan sin segmentar sus enlaces internos.
FRAGMENTS=[(4,'la le li lo lu ma me mi mo mu br pr tr ch ll rr',[145,515,1080,590]),
(4,'casa camino mañana pequeño lluvia trabajo escribir',[145,685,1080,767]),
(4,'El pingüino salió del río y caminó hacia el árbol.',[145,854,1025,930]),
(4,'¿Qué día es hoy? ¡Mañana habrá música en el jardín!',[143,1015,945,1093]),
(4,'Ana compró 12 lápices y 3 cuadernos por 8,50 euros.',[142,1190,965,1270]),
(4,'Mi letra cambia un poco cuando escribo deprisa.',[140,1355,870,1420]),
(4,'Hola, mi nombre es Darío y me gusta el calor. De pequeño viajaba a',[140,1590,1310,1665]),
(4,'Malaga todos los veranos y me lo pasaba muy bien.',[140,1670,1000,1765]),
(5,'Pa Pe Pi Po Pu Ea Ee Ei Eo Eu la le li lo lu',[170,984,975,1052]),
(5,'Pablo Paula Pedro Eva Elena Irene Inés IA',[165,1158,945,1225]),
(5,'balón playa palabra pequena intelixencia artificial',[170,1337,980,1425]),
(5,'Darío Juan Lucas',[175,1548,520,1610])]
for i,(p,t,b) in enumerate(FRAGMENTS):sample(p,t,i+1,b,'fragmento')

for i,(word,x1,x2) in enumerate([('Pablo',168,246),('Paula',270,347),('Pedro',373,452),('Eva',476,543),('Elena',554,642),('Irene',658,761),('Inés',776,862),('IA',880,939)]):
    sample(5,word,100+i,[x1,1158,x2,1225],'palabra')
for i,(word,x1,x2) in enumerate([('balón',172,261),('playa',278,360),('palabra',376,501),('pequena',511,633),('intelixencia',679,825),('artificial',846,976)]):
    sample(5,word,120+i,[x1,1337,x2,1425],'palabra')
for i,(word,x1,x2) in enumerate([('la',148,193),('le',207,247),('li',256,288),('lo',298,333),('lu',340,379),('ma',398,450),('me',464,518),('mi',536,582),('mo',588,635),('mu',647,704),('br',732,780),('pr',793,842),('tr',858,903),('ch',923,969),('ll',992,1025),('rr',1032,1083)]):
    sample(4,word,140+i,[x1,513,x2,591],'union')

# Muestras con repaso, manchas o formas que se apartan mucho del resto.
reject={(1,'u',3),(2,'K',4),(2,'M',4),(2,'Ñ',2),(2,'W',3),(2,'W',4),(3,'0',1),(3,'1',2),(3,'1',3),(3,'2',4),(3,'(',2),(5,'P',5)}
for r in records:
    if (r['ficha'],r['texto'],r['variante']) in reject:
        r['habilitada']=False;r['nota']='Conservada como referencia; excluida de composición por mancha, repaso o variante discordante.'

(D/'fuentes.json').write_text(json.dumps(sources,indent=2),encoding='utf-8')
(D/'biblioteca.json').write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8')
con=sqlite3.connect(D/'biblioteca.sqlite3');con.execute('CREATE TABLE IF NOT EXISTS muestras(id TEXT PRIMARY KEY, texto TEXT, tipo TEXT, ficha INTEGER, variante INTEGER, habilitada INTEGER, metadata TEXT)')
for r in records:con.execute('INSERT OR REPLACE INTO muestras VALUES(?,?,?,?,?,?,?)',(r['id'],r['texto'],r['tipo'],r['ficha'],r['variante'],int(r['habilitada']),json.dumps(r,ensure_ascii=False)))
con.commit();con.close()
for page in range(1,6):
    rows=[r for r in records if r['ficha']==page and r['tipo']=='caracter'];out=Image.new('RGB',(1200,((len(rows)+7)//8)*85),'white');dr=ImageDraw.Draw(out)
    for i,r in enumerate(rows):
        x=i%8*150;y=i//8*85;dr.text((x+3,y+2),r['texto']+' '+str(r['variante']),fill='black');im=Image.open(D/r['tinta']);im.thumbnail((135,61));out.paste(im,(x+5,y+22),im)
    if rows:out.save(D/'revision'/f'ficha-{page}.png')
body=''.join(f'<figure><img src="muestras/{r["id"]}.svg"><figcaption>{html.escape(r["texto"])} · {r["id"]}</figcaption></figure>' for r in records)
(D/'catalogo.html').write_text('<meta charset="utf-8"><title>Biblioteca de fichas</title><style>body{font:14px sans-serif}figure{display:inline-block;width:150px;height:100px;margin:8px}img{max-width:145px;height:65px}</style><h1>Muestras reales · contornos suavizados</h1>'+body,encoding='utf-8')
print(len(records),'muestras',sum(r['habilitada'] for r in records),'habilitadas')
