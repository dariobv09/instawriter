"""Consulta local sin dependencias externas: python consultar.py --letra a"""
import argparse,json,sqlite3
from pathlib import Path
p=argparse.ArgumentParser(description='Busca muestras reales de escritura.')
g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--letra');g.add_argument('--palabra')
p.add_argument('--estado',choices=['revisado','candidato','todos'],default='revisado')
p.add_argument('--foto',type=int)
p.add_argument('--limite',type=int,default=20)
args=p.parse_args()
root=Path(__file__).resolve().parent
db=sqlite3.connect(f'file:{(root/"caligrafia.sqlite3").as_posix()}?mode=ro',uri=True)
query='SELECT metadatos FROM muestras WHERE tipo=? AND texto=?'
values=['caracter' if args.letra is not None else 'palabra',args.letra if args.letra is not None else args.palabra]
if args.estado!='todos':query+=' AND estado=?';values.append(args.estado)
if args.foto is not None:query+=' AND foto=?';values.append(args.foto)
query+=' ORDER BY foto,id LIMIT ?';values.append(max(1,args.limite))
rows=[json.loads(r[0]) for r in db.execute(query,values)]
print(json.dumps(rows,ensure_ascii=False,indent=2))
db.close()
