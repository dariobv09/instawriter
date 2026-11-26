import csv
from pathlib import Path
p=Path(__file__).resolve().parent/'signos_directos.tsv'
rows=list(csv.DictReader(p.open(encoding='utf-8'),delimiter='\t'))
changes={'d004':{'y1':464,'y2':490},'d009':{'x1':925},'d011':{'x1':1363,'y1':520},'d013':{'x1':749},
         'd015':{'x2':802},'d017':{'x1':84},'d019':{'x2':238},'d020':{'y2':628}}
for row in rows:
    for k,v in changes.get(row['id'],{}).items():row[k]=str(v)
    if row['id'] not in ['d001','d016']:row['estado']='revisado'
with p.open('w',encoding='utf-8',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys(),delimiter='\t');w.writeheader();w.writerows(rows)
