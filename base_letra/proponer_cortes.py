import csv,json
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from construir_base import ink_layer,split_positions
R=Path(__file__).resolve().parent
rows=list(csv.DictReader((R/'seleccion.tsv').open(encoding='utf-8'),delimiter='\t'))
sources={m['foto']:Image.open(R/m['ruta']).convert('RGB') for m in json.loads((R/'fuentes.json').read_text(encoding='utf-8')) if 'ruta'in m}
alpha={n:ink_layer(im)[1] for n,im in sources.items() if n in {int(r['foto']) for r in rows}}
proposed={}
for page,start in enumerate(range(0,len(rows),16)):
    out=Image.new('RGB',(1200,1280),'white');d=ImageDraw.Draw(out)
    for i,r in enumerate(rows[start:start+16]):
        n=int(r['foto']);x1,y1,x2,y2=[int(r[k]) for k in ['x1','y1','x2','y2']];text=r['texto']
        cuts=split_positions(alpha[n][y1:y2,x1:x2],list(text),0)
        boundaries=[x1]+[x1+b for a,b in cuts]
        proposed[r['id']]={'cortes_x':boundaries,'indices_revisados':[]}
        im=sources[n].crop((x1,y1,x2,y2));scale=min(2,570/im.width)
        im=im.resize((round(im.width*scale),round(im.height*scale)))
        x=i%2*600;y=i//2*160
        out.paste(im,(x,y+32));d.text((x+3,y+3),r['id']+' '+text+' '+str(boundaries),fill='black')
        for j,cut in enumerate(boundaries):
            xx=x+round((cut-x1)*scale);d.line((xx,y+29,xx,min(y+159,y+32+im.height)),fill='red')
            if j<len(text):d.text((xx+2,y+18),str(j)+text[j],fill='red')
    out.save(R/'revision'/f'cortes-propuestos-{page}.jpg')
(R/'revision'/'cortes_propuestos.json').write_text(json.dumps(proposed,ensure_ascii=False,indent=2),encoding='utf-8')
