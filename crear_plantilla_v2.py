"""Genera la plantilla imprimible y las coordenadas de sus muestras."""
import json
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

OUT = Path(__file__).resolve().parent / 'output' / 'pdf'
OUT.mkdir(parents=True, exist_ok=True)
W, H = A4
c = canvas.Canvas(str(OUT / 'plantilla-mi-letra-v2.pdf'), pagesize=A4)
c.setTitle('Mi letra - Plantilla de muestras')
c.setAuthor('Proyecto letra')
samples = []

def text(x, y, value, size=10, color='#263746'):
    c.setFillColor(color)
    c.setFont('Helvetica', size)
    c.drawString(x*mm, y*mm, value)

def line(x1, y1, x2, y2, color='#B9C9D3', width=.4):
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.line(x1*mm,y1*mm,x2*mm,y2*mm)

def header(number, title, subtitle):
    text(15, 280, 'MI LETRA / MUESTRAS', 9, '#557789')
    text(15, 268, title, 22)
    text(15, 258, subtitle, 10)
    text(15, 247, 'Nombre: __________________________    Fecha: ______________', 10)
    line(15, 240, 195, 240)
    for x in (10,200):
        for y in (10,287):
            line(x-2,y,x+2,y,'#263746',.7)
            line(x,y-2,x,y+2,'#263746',.7)
    text(15, 17, 'LETRA-V2  |  A4  |  Imprimir a tamaño real (100 %)', 8)
    text(173, 17, f'{number} / 5', 8)

def glyph_page(number, title, chars):
    header(number, title, 'Escribe el carácter indicado una vez en cada casilla: cuatro muestras naturales.')
    for i, char in enumerate(chars):
        col, row = i % 2, i // 2
        x, top = 15 + col*92, 233-row*10
        text(x, top-6.5, char, 12)
        for variant in range(4):
            left, bottom = x+12+variant*17, top-9
            c.setStrokeColor('#C9D7DF')
            c.setLineWidth(.35)
            c.rect(left*mm,bottom*mm,16*mm,9*mm)
            line(left+1,bottom+2.5,left+15,bottom+2.5,'#CEDDE6',.25)
            samples.append(dict(page=number,character=char,variant=variant+1,
                box_mm=[left,bottom,16,9],baseline_mm=bottom+2.5))
    text(15, 48, 'Bolígrafo azul, siempre el mismo. Apoya las letras en la guía clara y deja margen dentro de cada casilla.', 9)
    text(15, 42, 'No repases ni calques: interesa conservar las diferencias de tu escritura habitual.', 9)
    text(15, 36, 'Escanea en color a 600 ppp, si puedes. Conserva la página completa y las cuatro cruces.', 9)
    c.showPage()

glyph_page(1, '01 / Minúsculas', list('abcdefghijklmnñopqrstuvwxyzáéíóúü'))
glyph_page(2, '02 / Mayúsculas', list('ABCDEFGHIJKLMNÑOPQRSTUVWXYZÁÉÍÓÚÜ'))
glyph_page(3, '03 / Números y signos', list('0123456789.,;:¿?¡!()[]+-=/%') + ['«','»','"',"'",'@','#','&','*','_'])
header(4, '04 / Uniones y ritmo', 'Copia cada ejemplo en la línea inferior con tu letra habitual, sin separar las letras.')
examples = [
    'la  le  li  lo  lu     ma  me  mi  mo  mu     br  pr  tr  ch  ll  rr',
    'casa  camino  mañana  pequeño  lluvia  trabajo  escribir',
    'El pingüino salió del río y caminó hacia el árbol.',
    '¿Qué día es hoy? ¡Mañana habrá música en el jardín!',
    'Ana compró 12 lápices y 3 cuadernos por 8,50 euros.',
    'Mi letra cambia un poco cuando escribo deprisa.',
]
for i, example in enumerate(examples):
    y = 230-i*25
    text(15,y,example,10)
    line(15,y-15,195,y-15)
text(15, 69, 'Ahora escribe dos líneas de un texto propio a tu velocidad normal:', 10)
line(15,55,195,55)
line(15,43,195,43)
text(15,29,'Si fotografías: hoja plana, luz uniforme, cámara paralela y sin sombras.',9)
c.showPage()
header(5, '05 / P, E, I y palabras', 'Repite con naturalidad: no intentes hacer todas las versiones iguales.')
for row,char in enumerate(['P','E','I']):
    baseline=220-row*21
    text(15,baseline+3,char,17)
    for v in range(7):
        left=32+v*23
        line(left,baseline,left+19,baseline)
        samples.append(dict(page=5,character=char,variant=v+5,box_mm=[left,baseline-5,19,17],baseline_mm=baseline))
examples5=['Pa Pe Pi Po Pu   Ea Ee Ei Eo Eu   Ia Ie Ii Io Iu',
           'Pablo  Paula  Pedro  Eva  Elena  Irene  Inés  IA',
           'balón  playa  palabra  pequena  intelixencia  artificial']
for i,value in enumerate(examples5):
    y=154-i*27
    text(15,y,value,10)
    line(15,y-16,195,y-16)
    samples.append(dict(page=5,text=value,box_mm=[15,y-22,180,20],baseline_mm=y-16))
text(15,68,'Escribe tu nombre y otros dos nombres como lo haces normalmente:',10)
line(15,53,195,53)
text(15,37,'Guarda el original sin compresión. No envíes capturas de pantalla del escaneo.',9)
text(15,30,'Si usas cámara: máxima resolución, una hoja por foto y los cuatro bordes visibles.',9)
c.showPage()
c.save()
(OUT / 'coordenadas-plantilla-v2.json').write_text(json.dumps({
    'version':'LETRA-V2','page_size_mm':[210,297],
    'coordinates':'Milímetros desde la esquina inferior izquierda; x, y, ancho, alto.',
    'samples': samples,
},ensure_ascii=False,indent=2),encoding='utf-8')
print(OUT / 'plantilla-mi-letra-v2.pdf')
