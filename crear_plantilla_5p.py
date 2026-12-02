"""Build the five-page A4 worksheet served by InstaWriter."""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from backend.worksheet import MARKERS, worksheet_cells

ROOT = Path(__file__).resolve().parent / "web"
TITLES = ("Minúsculas", "Mayúsculas", "Números y signos", "Uniones y palabras", "P, E, I y escritura libre")


def draw_page(pdf, page):
    pdf.setFillColor("#172532")
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(15*mm, 265*mm, f"{page:02d} / {TITLES[page-1]}")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(15*mm, 254*mm, "Escribe el ejemplo en cada casilla con tu letra habitual.")
    pdf.drawString(15*mm, 247*mm, "Usa tinta oscura, deja margen y conserva todas las marcas negras en la foto.")
    pdf.setFillColor("#000000")
    for x, y in (*MARKERS, (60+15*page, 287)):
        pdf.rect((x-2)*mm, (y-2)*mm, 4*mm, 4*mm, fill=1, stroke=0)
    for _, label, (x, y, width, height) in worksheet_cells(page):
        pdf.setStrokeColor("#d3dce2")
        pdf.setLineWidth(.35)
        pdf.rect(x*mm,y*mm,width*mm,height*mm)
        pdf.line((x+1)*mm,(y+2.7)*mm,(x+width-1)*mm,(y+2.7)*mm)
        pdf.setFillColor("#172532")
        if page <= 3:
            if x in (27,119):
                pdf.drawString((x-11)*mm,(y+2.5)*mm,label)
        elif page == 4:
            pdf.drawString(x*mm,(y+height+2)*mm,label)
        elif x == 32:
            pdf.drawString(20*mm,(y+4)*mm,label)
    if page >= 4:
        start = 95 if page == 4 else 145
        pdf.drawString(15*mm,start*mm,"Escribe un texto breve como lo harías normalmente.")
        pdf.setStrokeColor("#d3dce2")
        for y in range(start-14,32,-13):
            pdf.line(15*mm,y*mm,195*mm,y*mm)
    pdf.setFillColor("#172532")
    pdf.drawString(15*mm,16*mm,"INSTAWRITER / A4 / Imprimir al tamaño real (100 %)")
    pdf.drawRightString(195*mm,16*mm,f"{page} / 5")
    pdf.showPage()


def build():
    templates = ROOT / "templates"
    templates.mkdir(exist_ok=True)
    full = canvas.Canvas(str(ROOT/"plantilla-instawriter.pdf"), pagesize=A4, invariant=1)
    for page in range(1,6):
        draw_page(full,page)
        single = canvas.Canvas(str(templates/f"pagina-{page}.pdf"),pagesize=A4,invariant=1)
        draw_page(single,page)
        single.save()
    full.save()


if __name__ == "__main__":
    build()
