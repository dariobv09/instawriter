"""Recortes deterministas de fotografías: no dibuja ni genera trazos nuevos.

Dependencias: Python, Pillow y numpy. Ejecutar desde cualquier directorio.
Las etiquetas y cortes automáticos son candidatos, nunca muestras verificadas.
"""
from pathlib import Path
import csv, hashlib, html, json, math, sqlite3, unicodedata, sys
from collections import Counter, defaultdict
import numpy as np
from PIL import Image, ImageFilter, ImageDraw

ROOT=Path(__file__).resolve().parent
VERSION='1.0'

def read_tsv(name):
    with (ROOT/name).open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f,delimiter='\t'))

def ink_layer(im):
    rgb=np.asarray(im.convert('RGB'),dtype=np.float32)
    lum=rgb.mean(axis=2)
    small=im.convert('L').resize((max(1,im.width//4),max(1,im.height//4)))
    bg=small.filter(ImageFilter.MaxFilter(11)).filter(ImageFilter.GaussianBlur(3)).resize(im.size,Image.Resampling.BILINEAR)
    background=np.maximum(np.asarray(bg,dtype=np.float32),60)
    darkness=np.clip((background-lum)/background,0,1)
    blue=np.maximum(rgb[:,:,2]-(rgb[:,:,0]+rgb[:,:,1])/2,0)/background
    # Cuadrícula gris tenue: umbral de contraste. Se conserva la fuente intacta.
    signal=np.maximum((darkness-.18)/.20,np.minimum((blue-.025)/.09,(darkness-.08)/.15))
    alpha=(np.clip(signal,0,1)*255).astype('uint8')
    strong=((darkness>.32)|((blue>.045)&(darkness>.09))).astype('uint8')*255
    near=np.asarray(Image.fromarray(strong).filter(ImageFilter.MaxFilter(3)))>0
    alpha[~near]=0
    out=np.asarray(im.convert('RGBA')).copy()
    out[:,:,3]=alpha
    return Image.fromarray(out),alpha

def cw(ch):
    base=unicodedata.normalize('NFD',ch)[0]
    if base in 'ilI.,:;!\'': return .43
    if base in 'fjrt()': return .65
    if base in 'mwMW': return 1.4
    return 1.0

def split_positions(alpha, tokens, gap):
    """Alineación heurística por anchura y valles. NO es reconocimiento OCR."""
    h,w=alpha.shape
    weights=[sum(cw(ch) for ch in t) for t in tokens]
    total=sum(weights)+gap*max(0,len(tokens)-1)
    if total<=0: return []
    mass=(alpha>90).sum(axis=0).astype(float)
    mass=np.convolve(mass,np.ones(3)/3,mode='same')
    unit=w/total
    cuts=[0]; cumulative=0
    for i,weight in enumerate(weights[:-1]):
        cumulative+=weight
        expected=(cumulative+gap*(i+.5))*unit
        radius=max(3,unit*(1.7 if gap else .4))
        lo=max(cuts[-1]+1,int(expected-radius))
        hi=min(w-(len(tokens)-i-1),int(expected+radius)+1)
        if hi<=lo: cut=min(w-1,max(cuts[-1]+1,round(expected)))
        else:
            xs=np.arange(lo,hi)
            cost=mass[xs]/max(1,h*.3)+.4*((xs-expected)/radius)**2
            cut=int(xs[np.argmin(cost)])
        cuts.append(cut)
    cuts.append(w)
    return list(zip(cuts[:-1],cuts[1:]))

def trim_bbox(alpha,box,pad=2):
    x1,y1,x2,y2=map(int,box)
    active=np.argwhere(alpha[y1:y2,x1:x2]>70)
    if not len(active): return [x1,y1,x2,y2]
    top,left=active.min(axis=0);bottom,right=active.max(axis=0)+1
    return [max(x1,x1+int(left)-pad),max(y1,y1+int(top)-pad),min(x2,x1+int(right)+pad),min(y2,y1+int(bottom)+pad)]

def glyph_dir(ch):
    return f'U{ord(ch):04X}'

def main():
    for folder in ['lineas','palabras','letras','numeros','signos','revision','indices']:
        (ROOT/folder).mkdir(exist_ok=True)
    sources=json.loads((ROOT/'fuentes.json').read_text(encoding='utf-8'))
    originals={}; layers={}; alphas={}
    for s in sources:
        if 'ruta' not in s: continue
        n=s['foto']; im=Image.open(ROOT/s['ruta']).convert('RGB')
        originals[n]=im; layers[n],alphas[n]=ink_layer(im)
        print(f'Fuente {n}: tinta separada',flush=True)
    selected_only='--solo-seleccion' in sys.argv
    records=[json.loads(line) for line in (ROOT/'muestras.jsonl').read_text(encoding='utf-8').splitlines() if line] if selected_only else []
    records=[r for r in records if not r['id'].startswith(('s','d'))]
    manual_cuts={}
    cuts_path=ROOT/'cortes_revisados.json'
    if cuts_path.exists(): manual_cuts=json.loads(cuts_path.read_text(encoding='utf-8'))
    # IDs de selección con validación visual explícita de palabra.
    validated=set(json.loads((ROOT/'palabras_revisadas.json').read_text(encoding='utf-8'))) if (ROOT/'palabras_revisadas.json').exists() else set()

    def emit(ident,kind,text,n,box,parent='',context='',position=None,prev='',following='',status='candidato',risk='',baseline=None,xheight=None):
        x1,y1,x2,y2=map(int,box)
        if x2<=x1 or y2<=y1: return None
        if kind=='palabra': folder=ROOT/'palabras'/('revisadas' if status=='revisado' else 'candidatas')
        elif kind=='linea': folder=ROOT/'lineas'
        else:
            category='numeros' if text.isdigit() else ('letras' if text.isalpha() else 'signos')
            folder=ROOT/category/glyph_dir(text)
        folder.mkdir(parents=True,exist_ok=True)
        raw=folder/(ident+'-original.png'); clean=folder/(ident+'.png')
        originals[n].crop(box).save(raw)
        layers[n].crop(box).save(clean)
        a=alphas[n][y1:y2,x1:x2]
        if not np.any(a>70): risk=(risk+';sin_tinta_detectada').strip(';')
        record=dict(id=ident,tipo=kind,texto=text,foto=n,caja_px=list(map(int,box)),padre=parent,
            contexto=context,posicion=position,anterior=prev,siguiente=following,estado=status,
            riesgos=risk,original=raw.relative_to(ROOT).as_posix(),tinta=clean.relative_to(ROOT).as_posix(),
            linea_base_px=baseline,altura_x_px=xheight,medidas='estimadas' if baseline is not None else None,
            grupo_caligrafico=f'foto_{n:02d}',apta_para_componer=False,
            motivo_no_apta='Revisar máscara, escala, línea base y unión cursiva antes de composición definitiva.')
        records.append(record)
        return record

    def letters(word,record,n,full_box,baseline,xheight):
        if not word: return
        x1,y1,x2,y2=full_box
        a=alphas[n][y1:y2,x1:x2]
        cuts=split_positions(a,list(word),0)
        explicit=manual_cuts.get(record['id'])
        if explicit:
            assert len(explicit['cortes_x'])==len(word)+1,record['id']
            cuts=[(l-x1,r-x1) for l,r in zip(explicit['cortes_x'][:-1],explicit['cortes_x'][1:])]
        for j,(ch,(left,right)) in enumerate(zip(word,cuts)):
            if right<=left: continue
            box=trim_bbox(alphas[n],[x1+left,y1,x1+right,y2],pad=1)
            edge=(a[:,max(0,left-1):min(a.shape[1],left+2)]>90).sum()+(a[:,max(0,right-1):min(a.shape[1],right+2)]>90).sum()
            status='revisado' if explicit and j in explicit.get('indices_revisados',[]) else 'candidato'
            position='aislada' if len(word)==1 else ('inicial' if j==0 else 'final' if j==len(word)-1 else 'interior')
            emit(record['id']+f'-c{j:02d}','caracter',ch,n,box,parent=record['id'],context=word,
                position=position,prev=word[j-1] if j else '',following=word[j+1] if j+1<len(word) else '',
                status=status,risk='corte_en_trazo' if edge>4 else '',baseline=baseline-box[1],xheight=xheight)

    for i,row in enumerate([] if selected_only else read_tsv('lineas.tsv')):
        n=int(row['foto']);box=[int(row[k]) for k in ['x1','y1','x2','y2']]
        ident=f'f{n:02d}-l{i+1:03d}';x1,y1,x2,y2=box
        emit(ident,'linea',row['texto'],n,box,risk='anotacion_de_linea_sin_revision_de_cortes')
        a=alphas[n][y1:y2,x1:x2]
        baseline=y1+round((y2-y1)*.74);xh=max(8,(y2-y1)*.45)
        words=row['texto'].split()
        for j,(word,(left,right)) in enumerate(zip(words,split_positions(a,words,.8))):
            word_box=trim_bbox(alphas[n],[x1+left,y1,x1+right,y2])
            rec=emit(ident+f'-w{j:02d}','palabra',word,n,word_box,parent=ident,context=row['texto'],
                risk='alineacion_automatica_no_verificada',baseline=baseline-word_box[1],xheight=xh)
            if rec: letters(word,rec,n,word_box,baseline,xh)
        if (i+1)%25==0: print(f'{i+1} fragmentos procesados; {len(records)} registros',flush=True)

    for row in read_tsv('seleccion.tsv'):
        n=int(row['foto']);box=[int(row[k]) for k in ['x1','y1','x2','y2']]
        ident=row['id'];word=row['texto'];baseline=box[1]+round((box[3]-box[1])*.74);xh=max(8,(box[3]-box[1])*.45)
        rec=emit(ident,'palabra',word,n,box,context=word,status='revisado' if ident in validated else 'candidato',
            risk='coordenadas_manuales' if ident in validated else 'seleccion_pendiente_revision',baseline=baseline-box[1],xheight=xh)
        letters(word,rec,n,box,baseline,xh)

    if (ROOT/'signos_directos.tsv').exists():
        for row in read_tsv('signos_directos.tsv'):
            n=int(row['foto']);box=[int(row[k]) for k in ['x1','y1','x2','y2']]
            emit(row['id'],'caracter',row['texto'],n,box,context=row['contexto'],position='aislada',status=row['estado'],
                risk='recorte_manual',baseline=(box[3]-box[1])*.8,xheight=float(row['altura_x']))

    # Manifiesto legible y base consultable, con procedencia en cada recorte.
    with (ROOT/'muestras.jsonl').open('w',encoding='utf-8') as f:
        for r in records:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    db=sqlite3.connect(ROOT/'caligrafia.sqlite3')
    db.executescript('DROP TABLE IF EXISTS muestras; CREATE TABLE muestras(id TEXT PRIMARY KEY,tipo TEXT,texto TEXT,foto INTEGER,estado TEXT,contexto TEXT,posicion TEXT,anterior TEXT,siguiente TEXT,original TEXT,tinta TEXT,metadatos TEXT); CREATE INDEX buscar_texto ON muestras(tipo,texto,estado);')
    db.executemany('INSERT INTO muestras VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',[(r['id'],r['tipo'],r['texto'],r['foto'],r['estado'],r['contexto'],r['posicion'],r['anterior'],r['siguiente'],r['original'],r['tinta'],json.dumps(r,ensure_ascii=False)) for r in records])
    assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    db.commit();db.close()
    counts=Counter(r['tipo'] for r in records);verified=Counter(r['tipo'] for r in records if r['estado']=='revisado')
    stats={'version':VERSION,'fuentes_unicas':len(originals),'fotos_recibidas':len(sources),'registros':dict(counts),'revisados':dict(verified),'nota':'Los candidatos son alineaciones aproximadas, no etiquetas ni cortes verificados. No se ha generado ningún trazo.'}
    (ROOT/'resumen.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
    make_catalog(records,stats)
    print(json.dumps(stats,ensure_ascii=False),flush=True)

def make_catalog(records,stats):
    css='body{font:16px system-ui;margin:32px;background:#f7f5ef;color:#252b30}a{color:#225785}table{border-collapse:collapse}td,th{padding:7px 14px;border:1px solid #bbb}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}.card{background:white;border:1px solid #ddd;padding:12px;overflow-wrap:anywhere}.sample{height:100px;display:flex;align-items:center;justify-content:center;background:white}.sample img{max-width:100%;max-height:100px}.raw{max-width:100%;max-height:85px}.badge{font-weight:bold}small{color:#555}'
    def document(title,body):return '<!doctype html><html lang="es"><meta charset="utf-8"><title>'+html.escape(title)+'</title><style>'+css+'</style><body>'+body+'</body></html>'
    bychar=defaultdict(list)
    for r in records:
        if r['tipo']=='caracter':bychar[r['texto']].append(r)
    coverage=[];links=[]
    alphabet=list('abcdefghijklmnñopqrstuvwxyzáéíóúüABCDEFGHIJKLMNÑOPQRSTUVWXYZÁÉÍÓÚÜ0123456789.,;:¿?¡!()[]+-=/%«»\"\'')
    for ch in sorted(set(alphabet)|set(bychar),key=ord):
        group=bychar[ch];num=sum(r['estado']=='revisado' for r in group)
        coverage.append({'caracter':ch,'unicode':glyph_dir(ch),'muestras':len(group),'revisadas':num,'estado':'ausente' if not group else 'con_revisadas' if num else 'solo_candidatos'})
        name=glyph_dir(ch)+'.html'
        cards=[]
        group.sort(key=lambda r:(r['estado']!='revisado',not r['id'].startswith('s'),r['id']))
        for r in group:
            cards.append(card(r))
        body='<a href="../catalogo.html">Volver al catálogo</a><h1>'+html.escape(ch)+' · '+glyph_dir(ch)+'</h1><p>Recortes reales. Las muestras candidatas pueden incluir trazos de letras vecinas o etiquetas desalineadas. La escala de esta vista se adapta al recuadro; no es la escala de composición.</p><div class="grid">'+''.join(cards)+'</div>'
        (ROOT/'indices'/name).write_text(document(ch,body),encoding='utf-8')
        links.append('<tr><td><a href="indices/'+name+'">'+html.escape(ch)+'</a></td><td>'+str(len(group))+'</td><td>'+str(num)+'</td></tr>')
    with (ROOT/'cobertura.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=coverage[0].keys());w.writeheader();w.writerows(coverage)
    selected=[r for r in records if r['tipo']=='palabra' and r['id'].startswith('s')]
    (ROOT/'indices'/'palabras.html').write_text(document('Palabras seleccionadas','<a href="../catalogo.html">Volver</a><h1>Palabras seleccionadas</h1><p>Original y tinta extraída. La extracción puede perder trazos tenues; conserva siempre el original.</p><div class="grid">'+''.join(card(r) for r in selected)+'</div>'),encoding='utf-8')
    top='<h1>Base de tu letra</h1><p>Fotografías originales y recortes con procedencia. No contiene letras generadas.</p><p><strong>Revisado</strong>: recorte inspeccionado visualmente. <strong>Candidato</strong>: necesita revisar etiqueta, bordes y trazos antes de componer.</p><p>'+html.escape(json.dumps(stats['registros'],ensure_ascii=False))+'</p><p><a href="indices/palabras.html">Ver palabras seleccionadas</a> · <a href="cobertura.csv">Cobertura CSV</a> · <a href="LEEME.txt">Instrucciones y límites</a></p><table><tr><th>Letra / signo</th><th>Muestras</th><th>Revisadas</th></tr>'+''.join(links)+'</table>'
    (ROOT/'catalogo.html').write_text(document('Base de tu letra',top),encoding='utf-8')

def card(r):
    esc=html.escape
    return '<div class="card"><b>'+esc(r['texto'])+'</b> · <span class="badge">'+esc(r['estado'])+'</span><div class="sample"><img loading="lazy" src="../'+esc(r['tinta'])+'"></div><img class="raw" loading="lazy" src="../'+esc(r['original'])+'"><p>'+esc(r['id'])+' · Foto '+str(r['foto'])+'</p><small>Contexto: '+esc(r['contexto'])+'<br>Posición: '+str(r['posicion'] or '-')+' · vecinas: '+esc(r['anterior']+' | '+r['siguiente'])+'<br>'+esc(r['riesgos'])+'</small></div>'

if __name__=='__main__':main()
