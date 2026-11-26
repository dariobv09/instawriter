from pathlib import Path
import csv,json,sys
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parent

def main():
    mode=sys.argv[1] if len(sys.argv)>1 else 'palabras'
    if mode=='palabras':
        rows=list(csv.DictReader((ROOT/'seleccion.tsv').open(encoding='utf-8'),delimiter='\t'))
        sources={r['foto']:Image.open(ROOT/r['ruta']).convert('RGB') for r in json.loads((ROOT/'fuentes.json').read_text(encoding='utf-8')) if 'ruta'in r}
        items=[(r['id']+' '+r['texto'],sources[int(r['foto'])].crop(tuple(int(r[k]) for k in ['x1','y1','x2','y2']))) for r in rows]
    else:
        records=[json.loads(l) for l in (ROOT/'muestras.jsonl').read_text(encoding='utf-8').splitlines()]
        records=[r for r in records if r['tipo']=='caracter' and r['id'].startswith('s')]
        items=[]
        for r in records:
            ink=Image.open(ROOT/r['tinta']).convert('RGBA')
            paper=Image.new('RGBA',ink.size,'white');paper.alpha_composite(ink)
            items.append((r['id']+' '+r['texto'],paper.convert('RGB')))
    width,cols,cellh,per=1200,6,100,60
    for page,start in enumerate(range(0,len(items),per)):
        out=Image.new('RGB',(width,math_ceil(min(per,len(items)-start)/cols)*cellh),'white');d=ImageDraw.Draw(out)
        for i,(label,im) in enumerate(items[start:start+per]):
            im.thumbnail((width//cols-8,70));x=i%cols*(width//cols);y=i//cols*cellh
            d.text((x+3,y+2),label,fill='black');out.paste(im,(x+3,y+24))
        out.save(ROOT/'revision'/f'{mode}-{page:02d}.jpg')
    print(f'{len(items)} muestras, {(len(items)+per-1)//per} hojas')

def math_ceil(n):return int(-(-n//1))
if __name__=='__main__':main()
