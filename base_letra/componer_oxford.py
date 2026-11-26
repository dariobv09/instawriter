"""PDF vectorial continuo, bases sobre retícula física de 5 mm, sin imprimirla."""
import argparse,json,math
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from pypdf import PdfReader
from componer_vectorial import Writer
R=Path(__file__).resolve().parent;OUT=R.parent/'output/pdf'

class OxfordWriter(Writer):
    def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.forms=set()
    def word(self,text):
        if not any(ch in text for ch in '₂°'):
            result=[]
            for bit in super().word(text):
                # Algunos enlaces fotografiados tienen ascendentes excepcionales.
                # Usar las letras reales aisladas a 16 pt evita solapar renglones
                # sin deformar trazos ni cambiar los pasos exactos de 10 mm.
                if bit[5]>7.7*mm and len(bit[0]['texto'])>1:
                    result.extend(self.item(ch,self.bank) for ch in bit[0]['texto'])
                else:result.append(bit)
            return result
        bits=[]
        for ch in text:
            if ch in '₂°':
                b=list(self.item('2' if ch=='₂' else 'o',self.bank));factor=.60 if ch=='₂' else .37
                b[3]*=factor;b[4]*=factor;b[5]=b[5]*factor+(-self.xh*.32 if ch=='₂' else self.xh*.85)
                bits.append(tuple(b))
            else:bits.extend(super().word(ch))
        return bits
    def draw(self,bits,x,baseline):
        for r,paths,bb,scale,width,up in bits:
            c=self.c;name='sample_'+r['id']
            if name not in self.forms:
                c.beginForm(name,0,0,r['width'],r['height']);p=c.beginPath()
                for loop in paths:
                    cur=((loop[-1][0]+loop[0][0])/2,(loop[-1][1]+loop[0][1])/2);p.moveTo(*cur)
                    for j,pt in enumerate(loop):
                        nxt=loop[(j+1)%len(loop)];end=((pt[0]+nxt[0])/2,(pt[1]+nxt[1])/2)
                        p.curveTo(cur[0]+2/3*(pt[0]-cur[0]),cur[1]+2/3*(pt[1]-cur[1]),end[0]+2/3*(pt[0]-end[0]),end[1]+2/3*(pt[1]-end[1]),*end);cur=end
                    p.close()
                c.setFillGray(0);c.drawPath(p,stroke=0,fill=1,fillMode=0);c.endForm();self.forms.add(name)
            c.saveState();c.translate(x,baseline+up);c.scale(scale,-scale);c.translate(-bb[0],-bb[1]);c.doForm(name);c.restoreState()
            x+=width+self.size*.018

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--grid-origin-y',type=float,default=20);ap.add_argument('--confirmed',action='store_true');args=ap.parse_args()
    status='medida-confirmada' if args.confirmed else 'alineacion-provisional'
    target=OUT/f'clima-oxford-16pt-{status}.pdf';c=canvas.Canvas(str(target),pagesize=A4,pageCompression=1)
    c.setTitle('Clima - letra manuscrita vectorial - Oxford A4');w=OxfordWriter(c,16,True,71)
    text=(R/'texto-clima-oxford.txt').read_text(encoding='utf-8').strip()
    paras=[' '.join(p.split()) for p in text.split('\n\n')]
    left=25*mm;right=195*mm;W,H=A4;top=args.grid_origin_y+10;bottom=277;step=5
    assert 10<=top<60
    def shape(words):
        lines=[];line=[];used=0
        for token in words:
            bits=w.word(token);width=w.width(bits);assert width<=right-left,token
            if line and used+16/3+width>right-left:lines.append(line);line=[];used=0
            line.append((token,bits,width));used+=width+(16/3 if used else 0)
        if line:lines.append(line)
        out=[]
        for line in lines:
            bits=[b for token,bs,wi in line for b in bs];asc=max(b[5] for b in bits);desc=max((b[2][3]-b[2][1])*b[3]-b[5] for b in bits)
            out.append({'words':line,'ascent':asc/mm,'descent':max(0,desc/mm)})
        return out
    page=1;nextbase=top;previous=None;placed=[];paragraphs=[];gridlines=[]
    for paraindex,para in enumerate(paras):
        lines=shape(para.split());bases=[];base=nextbase
        for i,line in enumerate(lines):
            if i:
                needed=lines[i-1]['descent']+line['ascent']+.7
                base+=max(10,math.ceil(needed/step)*step)
            elif previous:
                base=max(base,previous['base']+math.ceil((previous['descent']+line['ascent']+.7)/step)*step)
            bases.append(base)
        # Mantener el párrafo completo cuando cabe en una página vacía.
        if bases[-1]+lines[-1]['descent']>bottom:
            c.showPage();page+=1;shift=bases[0]-top;bases=[b-shift for b in bases];previous=None
        assert bases[-1]+lines[-1]['descent']<=bottom,'Párrafo demasiado largo para una página'
        paragraphs.append({'parrafo':paraindex+1,'pagina':page,'lineas':len(lines)})
        for line,base in zip(lines,bases):
            assert base-line['ascent']>=args.grid_origin_y
            assert abs((base-args.grid_origin_y)/step-round((base-args.grid_origin_y)/step))<1e-7
            x=left;baseline=H-base*mm;gridlines.append({'pagina':page,'base_mm_desde_arriba':base,'ascenso_mm':line['ascent'],'descenso_mm':line['descent']})
            for token,bits,width in line['words']:
                w.draw(bits,x,baseline);placed.append({'texto':token,'pagina':page,'parrafo':paraindex+1,'x_mm':x/mm,'base_mm':base,'ancho_mm':width/mm});x+=width+16/3
            assert x-16/3<=right+.001
            previous={'base':base,'descent':line['descent']}
        nextbase=bases[-1]+15
    c.save()
    assert [p['texto'] for p in placed]==text.split()
    assert len(paras)==23
    reader=PdfReader(target);assert len(reader.pages)==page
    for pg in reader.pages:
        assert abs(float(pg.mediabox.width)-W)<.01 and abs(float(pg.mediabox.height)-H)<.01
        assert not list(pg.images),'El PDF debe ser vectorial, sin imágenes'
    metadata={'paginas':page,'parrafos':len(paras),'palabras':len(placed),'texto_integro_verificado':True,'pdf_vectorial_sin_imagenes':True,'tamano_pt':16,'cuadricula_mm':5,'salto_base_mm':10,'origen_y_mm':args.grid_origin_y,'origen_confirmado':args.confirmed,'margen_izquierdo_mm':25,'limite_derecho_mm':195,'simbolos_derivados':{'₂':'muestra manuscrita 2 reducida y desplazada','°':'muestra manuscrita o reducida y elevada'},'curvas_reutilizadas':len(w.forms),'tamano_archivo_bytes':target.stat().st_size,'parrafos_distribucion':paragraphs,'lineas':gridlines,'colocaciones':placed}
    target.with_suffix('.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in metadata.items() if k not in ['colocaciones','lineas','parrafos_distribucion']},ensure_ascii=True));print(target)

if __name__=='__main__':main()
