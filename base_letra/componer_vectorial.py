"""Compone contornos de muestras reales, alternando variantes sin deformación aleatoria."""
import json,random,unicodedata,statistics
import numpy as np
from PIL import Image
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
R=Path(__file__).resolve().parent;LIB=R/'fichas_v2';OUT=R.parent/'output/pdf'

class Writer:
    def __init__(self,c,size=16,thin=True,seed=24):
        self.c=c;self.size=size;self.xh=size*.54;self.thin=thin;self.rng=random.Random(seed);self.used=[];self.queues={};self.previous={}
        self.bank={};self.words={};self.joins={}
        for r in json.loads((LIB/'biblioteca.json').read_text(encoding='utf-8')):
            if not r['habilitada']:continue
            target=self.bank if r['tipo']=='caracter' else self.words if r['tipo']=='palabra' else self.joins if r['tipo']=='union' else None
            if target is not None:target.setdefault(r['texto'],[]).append(r)
        # Las muestras P/E/I aisladas de la quinta ficha son las más limpias.
        for ch in 'PEI':self.bank[ch]=[r for r in self.bank[ch] if r['ficha']==5]

    def pick(self,key,bank):
        candidates=bank[key]
        if not self.queues.get(key):
            q=list(candidates);self.rng.shuffle(q)
            if len(q)>1 and q[-1]['id']==self.previous.get(key):q[0],q[-1]=q[-1],q[0]
            self.queues[key]=q
        rec=self.queues[key].pop();self.previous[key]=rec['id'];self.used.append(rec['id']);return rec

    def proportions(self,ch):
        base=unicodedata.normalize('NFD',ch)[0]
        up=1.65 if base.isupper() or base in 'bdhkl' else 1.55 if base in 'it' else 1.50 if base=='f' else 1
        down=.65 if base in 'gpqjy' else .25 if base=='f' else 0
        if base=='j':up=1.45
        if len(unicodedata.normalize('NFD',ch))>1:up+=.4
        if ch in '.,':up=.16;down=.30 if ch==',' else 0
        if ch in '()[]!?¿¡':up=1.65
        if ch in ':;':up=.8;down=.25 if ch==';' else 0
        if ch in '-_=+':up=.55
        if ch.isdigit():up=1.55
        return up,down

    def item(self,text,bank):
        r=self.pick(text,bank);paths=r['paths'] if self.thin else r['paths_original']
        # Medir siempre el original: afinar no altera escala ni línea de apoyo.
        pts=[p for contour in r['paths_original'] for p in contour];xs,ys=zip(*pts);bbox=[min(xs),min(ys),max(xs),max(ys)]
        up=max(self.proportions(ch)[0] for ch in text);down=max(self.proportions(ch)[1] for ch in text)
        scale=self.xh*(up+down)/(bbox[3]-bbox[1]);width=(bbox[2]-bbox[0])*scale
        ascent=up*self.xh
        if len(text)>1 and any(ch in 'aemnou' for ch in text):
            alpha=np.array(Image.open(LIB/r['tinta']).getchannel('A'))
            rows=(alpha>90).sum(axis=1);rows=np.convolve(rows,[.25,.5,.25],mode='same');active=rows>rows.max()*.38
            runs=[];start=None
            for i,on in enumerate(list(active)+[False]):
                if on and start is None:start=i
                if not on and start is not None:runs.append((start,i));start=None
            lo,hi=max(runs,key=lambda q:q[1]-q[0])
            if hi-lo>=5:
                scale=self.xh/(hi-lo);width=(bbox[2]-bbox[0])*scale;ascent=(hi-bbox[1])*scale
        return r,paths,bbox,scale,width,ascent

    def word(self,text):
        if text in self.words:return [self.item(text,self.words)]
        bits=[];i=0
        while i<len(text):
            pair=text[i:i+2]
            if pair in self.joins:
                bits.append(self.item(pair,self.joins));i+=2
            else:
                ch=text[i]
                if ch not in self.bank:raise ValueError(f'Carácter sin muestra fiable: {ch!r}')
                bits.append(self.item(ch,self.bank));i+=1
        return bits

    def width(self,bits):return sum(b[4] for b in bits)+max(0,len(bits)-1)*self.size*.018

    def draw(self,bits,x,baseline):
        for r,paths,bb,scale,width,up in bits:
            c=self.c;c.saveState();c.translate(x,baseline+up);c.scale(scale,-scale);c.translate(-bb[0],-bb[1]);p=c.beginPath()
            for loop in paths:
                start=((loop[-1][0]+loop[0][0])/2,(loop[-1][1]+loop[0][1])/2);p.moveTo(*start);cur=start
                for j,pt in enumerate(loop):
                    nxt=loop[(j+1)%len(loop)];end=((pt[0]+nxt[0])/2,(pt[1]+nxt[1])/2)
                    p.curveTo(cur[0]+2/3*(pt[0]-cur[0]),cur[1]+2/3*(pt[1]-cur[1]),end[0]+2/3*(pt[0]-end[0]),end[1]+2/3*(pt[1]-end[1]),*end);cur=end
                p.close()
            c.setFillGray(0);c.drawPath(p,stroke=0,fill=1,fillMode=0);c.restoreState()
            x+=width+self.size*.018

def compose(size=16):
    OUT.mkdir(exist_ok=True,parents=True);text=(R/'texto-ia.txt').read_text(encoding='utf-8').strip()
    pdf=OUT/f'intelixencia-artificial-fichas-vectorial-{size:g}pt.pdf';c=canvas.Canvas(str(pdf),pagesize=A4);w=Writer(c,size)
    c.setTitle('Letra real: variantes y trazo fino');W,H=A4;left=48;right=W-48;y=H-64;x=left;lead=size*1.75;placements=[];page=1
    for para in text.split('\n\n'):
        for word in para.split():
            bits=w.word(word);width=w.width(bits)
            if x+width>right:x=left;y-=lead
            if y<55:c.showPage();page+=1;x=left;y=H-64
            w.draw(bits,x,y);placements.append({'texto':word,'pagina':page,'x_pt':x,'base_pt':y,'ancho_pt':width});x+=width+size/3
        x=left;y-=lead+9
    c.save()
    assert [p['texto'] for p in placements]==text.split()
    (OUT/f'intelixencia-artificial-fichas-vectorial-{size:g}pt.json').write_text(json.dumps({'size_pt':size,'vectorial':True,'trazo':'fino','muestras':w.used,'colocaciones':placements},ensure_ascii=False,indent=2),encoding='utf-8')
    # Prueba controlada: exactamente las mismas muestras, misma escala exterior.
    pdf2=OUT/'prueba-trazo-y-variantes.pdf';c=canvas.Canvas(str(pdf2),pagesize=A4)
    c.setFont('Helvetica',17);c.drawString(48,H-50,'Tu letra: contornos y variantes reales')
    c.setFont('Helvetica',10);c.drawString(48,H-72,'16 pt · boli negro · imprimir al 100 %')
    for row,thin in enumerate([False,True]):
        yy=H-125-row*95;c.setFillColorRGB(.2,.2,.2);c.setFont('Helvetica',10);c.drawString(48,yy+23,'Trazo extraído' if not thin else 'Trazo afinado (nuevo ajuste)')
        wr=Writer(c,16,thin,24);x=48
        for token in 'A intelixencia artificial. Pablo Eva Irene IA.'.split():
            bits=wr.word(token);ww=wr.width(bits)
            if x+ww>W-48:x=48;yy-=30
            wr.draw(bits,x,yy);x+=ww+6
    wr=Writer(c,16,True,31);yy=H-355
    for line in ['P P P P P P P   E E E E E E E   I I I I I I I','a a a a   e e e e   m m m m   n n n n','casa casa casa casa   palabra palabra','la le li lo lu   ma me mi mo mu   br pr tr ch ll rr','á é í ó ú ü ñ   ¿Qué? ¡Si!   0123456789']:
        x=48
        for word in line.split():
            bits=wr.word(word);ww=wr.width(bits)
            if x+ww>W-48:x=48;yy-=29
            wr.draw(bits,x,yy);x+=ww+7
        yy-=48
    c.save();print(pdf);print(pdf2)

if __name__=='__main__':
    import sys
    compose(float(sys.argv[1]) if len(sys.argv)>1 else 16)
