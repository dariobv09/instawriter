"""Genera la plantilla imprimible de 7 páginas (10 muestras por carácter) y sus coordenadas."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PDF_OUT = ROOT / "web" / "plantilla-instawriter.pdf"
COORDS_OUT = ROOT / "backend" / "template_v3_coords.json"

MM = 72.0 / 25.4
W_MM, H_MM = 210.0, 297.0
LEFT_MM = 16.0
RIGHT_MM = 194.0
LABEL_W_MM = 15.0
SAMPLES_PER_CHAR = 10

WINANSI_MAP = {
    "€": "\x80",
    "−": "-",
    "–": "\x96",
}


def _pdf_escape(text: str) -> str:
    out = []
    for ch in text:
        mapped = WINANSI_MAP.get(ch, ch)
        code = ord(mapped)
        byte = code if 32 <= code <= 255 else ord("?")
        c = chr(byte)
        if c in ("\\", "(", ")"):
            out.append("\\" + c)
        else:
            out.append(c)
    return "".join(out)


class PurePdfBuilder:
    def __init__(self) -> None:
        self.pages: list[list[str]] = []
        self.cmds: list[str] = []

    def new_page(self) -> None:
        if self.cmds:
            self.pages.append(self.cmds)
        self.cmds = []

    def finish(self) -> bytes:
        if self.cmds:
            self.pages.append(self.cmds)
            self.cmds = []
        objects: list[str] = [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        ]
        kids: list[str] = []
        for page_cmds in self.pages:
            stream_data = "\n".join(page_cmds)
            stream_bytes = stream_data.encode("latin-1", errors="replace")
            page_obj_num = len(objects) + 1
            kids.append(f"{page_obj_num} 0 R")
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W_MM * MM:.2f} {H_MM * MM:.2f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_obj_num + 1} 0 R >>"
            )
            objects.append(
                f"<< /Length {len(stream_bytes)} >>\nstream\n{stream_data}\nendstream"
            )
        objects[1] = f"<< /Type /Pages /Count {len(self.pages)} /Kids [{' '.join(kids)}] >>"

        buf = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for idx, obj in enumerate(objects, start=1):
            offsets.append(len(buf))
            buf.extend(f"{idx} 0 obj\n{obj}\nendobj\n".encode("latin-1", errors="replace"))
        xref_pos = len(buf)
        buf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
        for off in offsets[1:]:
            buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        buf.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        )
        return bytes(buf)

    def rect(self, x_mm: float, y_top_mm: float, w_mm: float, h_mm: float, *, fill_gray: float | None = None, stroke_gray: float = 0.72, lw: float = 0.5) -> None:
        y_bot = (H_MM - y_top_mm - h_mm) * MM
        x = x_mm * MM
        w = w_mm * MM
        h = h_mm * MM
        if fill_gray is not None:
            self.cmds.append(f"q {fill_gray:.3f} g {x:.2f} {y_bot:.2f} {w:.2f} {h:.2f} re f Q")
        if stroke_gray is not None:
            self.cmds.append(f"q {lw:.2f} w {stroke_gray:.3f} G {x:.2f} {y_bot:.2f} {w:.2f} {h:.2f} re S Q")

    def line(self, x1_mm: float, y1_top_mm: float, x2_mm: float, y2_top_mm: float, *, gray: float = 0.75, lw: float = 0.45, dashed: bool = False) -> None:
        x1, y1 = x1_mm * MM, (H_MM - y1_top_mm) * MM
        x2, y2 = x2_mm * MM, (H_MM - y2_top_mm) * MM
        dash = "[3 2] 0 d " if dashed else ""
        self.cmds.append(f"q {lw:.2f} w {gray:.3f} G {dash}{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q")

    def text(self, x_mm: float, y_top_mm: float, value: str, *, size: float = 10.0, bold: bool = False, gray: float = 0.1, align_right: bool = False) -> None:
        font = "/F2" if bold else "/F1"
        est_w_pt = len(value) * size * 0.50
        x_pt = x_mm * MM - (est_w_pt if align_right else 0.0)
        y_pt = (H_MM - y_top_mm) * MM
        self.cmds.append(
            f"BT {gray:.3f} g {font} {size:.1f} Tf 1 0 0 1 {x_pt:.2f} {y_pt:.2f} Tm ({_pdf_escape(value)}) Tj ET"
        )


def draw_chrome(pdf: PurePdfBuilder, page_num: int, total_pages: int = 7) -> None:
    # 4 corner registration crosses at (10, 10), (200, 10), (10, 287), (200, 287) mm from bottom-left.
    for cx in (10.0, 200.0):
        for cy_top in (10.0, 287.0):
            pdf.line(cx - 2.0, cy_top, cx + 2.0, cy_top, gray=0.1, lw=0.7)
            pdf.line(cx, cy_top - 2.0, cx, cy_top + 2.0, gray=0.1, lw=0.7)
    pdf.text(LEFT_MM, 284.0, "Instawriter", size=8.5, gray=0.35)
    pdf.text(RIGHT_MM, 284.0, f"Page {page_num} of {total_pages}", size=8.5, gray=0.35, align_right=True)


def draw_section_banner(pdf: PurePdfBuilder, y_top: float, title: str, subtitle: str) -> float:
    pdf.rect(LEFT_MM, y_top, RIGHT_MM - LEFT_MM, 9.5, fill_gray=0.955, stroke_gray=0.80, lw=0.5)
    pdf.rect(LEFT_MM, y_top, 1.5, 9.5, fill_gray=0.10, stroke_gray=None)
    pdf.text(LEFT_MM + 4.5, y_top + 6.3, title, size=11.5, bold=True, gray=0.1)
    pdf.text(LEFT_MM, y_top + 14.5, subtitle, size=8.5, gray=0.25)
    return y_top + 18.0


def draw_char_rows(
    pdf: PurePdfBuilder,
    coords: list[dict],
    page_num: int,
    chars: list[str],
    y_start: float,
    row_h: float = 10.6,
) -> float:
    grid_w = RIGHT_MM - LEFT_MM
    cell_w = (grid_w - LABEL_W_MM) / SAMPLES_PER_CHAR
    y = y_start
    for ch in chars:
        pdf.rect(LEFT_MM, y, grid_w, row_h, stroke_gray=0.75, lw=0.45)
        pdf.rect(LEFT_MM, y, LABEL_W_MM, row_h, fill_gray=0.985, stroke_gray=0.45, lw=0.55)
        pdf.text(LEFT_MM + 5.8, y + row_h * 0.63, ch, size=10.5, bold=True, gray=0.1)
        baseline_top = y + row_h * 0.72
        for v in range(SAMPLES_PER_CHAR):
            cx = LEFT_MM + LABEL_W_MM + v * cell_w
            if v > 0:
                pdf.line(cx, y, cx, y + row_h, gray=0.86, lw=0.35)
            pdf.line(cx + 1.5, baseline_top, cx + cell_w - 1.5, baseline_top, gray=0.70, lw=0.35, dashed=True)
            coords.append(
                {
                    "page": page_num,
                    "type": "caracter",
                    "text": ch,
                    "variant": v + 1,
                    "box_top_mm": [round(cx + 0.6, 2), round(y + 0.6, 2), round(cell_w - 1.2, 2), round(row_h - 1.2, 2)],
                }
            )
        y += row_h
    return y


def draw_writing_rows(
    pdf: PurePdfBuilder,
    coords: list[dict],
    page_num: int,
    title: str,
    prompts: list[str],
    y_start: float,
    row_h: float = 19.5,
) -> float:
    grid_w = RIGHT_MM - LEFT_MM
    pdf.rect(LEFT_MM, y_start, grid_w, 7.5, fill_gray=0.97, stroke_gray=0.25, lw=0.6)
    pdf.text(LEFT_MM + 3.0, y_start + 5.1, title, size=8.5, bold=True, gray=0.1)
    y = y_start + 7.5
    for idx, prompt in enumerate(prompts, start=1):
        pdf.rect(LEFT_MM, y, grid_w, row_h, stroke_gray=0.35, lw=0.5)
        pdf.text(LEFT_MM + 3.0, y + 5.2, prompt, size=8.5, bold=True, gray=0.12)
        base_top = y + row_h - 4.2
        pdf.line(LEFT_MM + 3.0, base_top, RIGHT_MM - 3.0, base_top, gray=0.65, lw=0.4)
        coords.append(
            {
                "page": page_num,
                "type": "fragmento",
                "text": prompt,
                "variant": idx,
                "box_top_mm": [round(LEFT_MM + 2.0, 2), round(y + 6.5, 2), round(grid_w - 4.0, 2), round(row_h - 7.5, 2)],
            }
        )
        y += row_h
    return y


def build_template() -> None:
    pdf = PurePdfBuilder()
    coords: list[dict] = []

    p1_chars = list("abcdefghijklmnñopqr")
    p2_chars = list("stuvwxyzáéíóúü")
    p2_upper = list("ABCDEFG")
    p3_upper = list("HIJKLMNÑOPQRSTUVWXYZÁÉÍ")
    p4_upper = list("ÓÚÜ")
    p4_nums = list("0123456789.,;:¿?¡")
    p5_syms = list("!()[]+−×=/%") + ["«", "»", '"', "-", "#", "@", "&", "€"]
    p7_chars = ["P", "E", "I", "p", "e", "i"]

    # Page 1
    pdf.new_page()
    draw_chrome(pdf, 1)
    pdf.rect(LEFT_MM, 17.5, RIGHT_MM - LEFT_MM, 12.0, stroke_gray=0.2, lw=0.7)
    pdf.text(LEFT_MM + 3.5, 25.3, "Instawriter", size=14.0, bold=True, gray=0.1)
    pdf.text(RIGHT_MM - 3.5, 25.0, "PLANTILLA DE CALIGRAFÍA IA · 10 MUESTRAS POR CARÁCTER", size=8.5, gray=0.25, align_right=True)
    y = draw_section_banner(
        pdf,
        35.0,
        "Ficha 01 / Minúsculas",
        "Escribe el carácter indicado una vez en cada casilla: diez muestras naturales apoyadas en la guía base.",
    )
    draw_char_rows(pdf, coords, 1, p1_chars, y, row_h=11.4)

    # Page 2
    pdf.new_page()
    draw_chrome(pdf, 2)
    y = draw_char_rows(pdf, coords, 2, p2_chars, 18.0, row_h=10.4)
    y = draw_section_banner(
        pdf,
        y + 5.0,
        "Ficha 02 / Mayúsculas",
        "Escribe cada letra mayúscula una vez por casilla manteniendo tu altura e inclinación habituales.",
    )
    draw_char_rows(pdf, coords, 2, p2_upper, y, row_h=10.6)

    # Page 3
    pdf.new_page()
    draw_chrome(pdf, 3)
    draw_char_rows(pdf, coords, 3, p3_upper, 18.0, row_h=10.8)

    # Page 4
    pdf.new_page()
    draw_chrome(pdf, 4)
    y = draw_char_rows(pdf, coords, 4, p4_upper, 18.0, row_h=10.6)
    y = draw_section_banner(
        pdf,
        y + 5.0,
        "Ficha 03 / Números y signos",
        "Escribe cada número, signo de puntuación o símbolo matemático diez veces para evitar errores de reconocimiento en deberes.",
    )
    draw_char_rows(pdf, coords, 4, p4_nums, y, row_h=10.8)

    # Page 5
    pdf.new_page()
    draw_chrome(pdf, 5)
    y = draw_char_rows(pdf, coords, 5, p5_syms, 18.0, row_h=10.6)
    draw_section_banner(
        pdf,
        y + 5.0,
        "Ficha 04 / Uniones, sílabas y ritmo natural",
        "Copia cada ejemplo en la línea inferior con tu letra habitual, sin separar artificialmente las letras, para entrenar las ligaduras y el espaciado.",
    )

    # Page 6
    pdf.new_page()
    draw_chrome(pdf, 6)
    p6_prompts = [
        "la le li lo lu   ma me mi mo mu   br pr tr ch ll rr   qu gu gü",
        "de del al el en un una por para con sin sobre entre hacia desde",
        "casa camino mañana pequeño lluvia trabajo escribir ejercicio cuaderno",
        "El pingüino salió del río y caminó hacia el árbol.",
        "¿Qué día es hoy? ¡Mañana habrá música en el jardín!",
        "Ana compró 12 lápices y 3 cuadernos por 8,50 € en total.",
        "Si x + 4 = 10, entonces x = 6 (25 % de 24 = 6).",
        "Mi letra cambia un poco cuando escribo deprisa en clase.",
        "Ahora escribe tres líneas de un texto propio a tu velocidad normal (línea 1):",
        "Texto libre a velocidad normal (línea 2):",
        "Texto libre a velocidad normal (línea 3):",
    ]
    draw_writing_rows(pdf, coords, 6, "Muestra modelo y renglón de escritura natural", p6_prompts, 18.0, row_h=21.8)

    # Page 7
    pdf.new_page()
    draw_chrome(pdf, 7)
    y = draw_section_banner(
        pdf,
        18.0,
        "Ficha 05 / Refuerzo de caracteres clave (P, E, I) y palabras frecuentes",
        "Repite con naturalidad: no intentes hacer todas las versiones idénticas; la IA necesita capturar tus microvariaciones reales.",
    )
    y = draw_char_rows(pdf, coords, 7, p7_chars, y + 1.0, row_h=10.5)
    p7_prompts = [
        "Pa Pe Pi Po Pu   Ea Ee Ei Eo Eu   Ia Ie Ii Io Iu",
        "Pablo Paula Pedro Eva Elena Irene Inés IA Instawriter",
        "balón playa palabra pequeña inteligencia artificial resumen tema",
        "Escribe tu nombre completo y otros dos nombres como lo haces normalmente:",
        "Escribe la fecha de hoy y el título de una asignatura (ej. Historia, Matemáticas):",
    ]
    y = draw_writing_rows(
        pdf,
        coords,
        7,
        "Combinaciones silábicas, nombres propios y palabras de refuerzo",
        p7_prompts,
        y + 5.0,
        row_h=19.5,
    )
    pdf.rect(LEFT_MM, y + 5.0, RIGHT_MM - LEFT_MM, 26.0, fill_gray=0.97, stroke_gray=0.25, lw=0.6)
    pdf.text(LEFT_MM + 3.5, y + 11.0, "Instrucciones de captura Instawriter:", size=8.5, bold=True, gray=0.1)
    pdf.text(
        LEFT_MM + 3.5,
        y + 16.0,
        "Usa siempre el mismo bolígrafo (preferiblemente azul o negro). Apoya las letras en la guía base dejando margen",
        size=8.0,
        gray=0.2,
    )
    pdf.text(
        LEFT_MM + 3.5,
        y + 20.5,
        "dentro de cada casilla, sin repasar ni calcar. Escanea en color a 600 ppp o fotografía con luz uniforme, hoja plana,",
        size=8.0,
        gray=0.2,
    )
    pdf.text(
        LEFT_MM + 3.5,
        y + 25.0,
        "cámara paralela sin sombras y conservando las cuatro marcas de esquina (+). Guarda el archivo original sin compresión.",
        size=8.0,
        gray=0.2,
    )

    PDF_OUT.parent.mkdir(parents=True, exist_ok=True)
    PDF_OUT.write_bytes(pdf.finish())
    COORDS_OUT.write_text(
        json.dumps(
            {
                "version": "INSTAWRITER-V3",
                "pages": 7,
                "samples_per_char": SAMPLES_PER_CHAR,
                "crosses_top_mm": [[10.0, 10.0], [200.0, 10.0], [10.0, 287.0], [200.0, 287.0]],
                "samples": coords,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Generated {PDF_OUT} ({PDF_OUT.stat().st_size} bytes) and {COORDS_OUT} ({len(coords)} boxes)")


if __name__ == "__main__":
    build_template()
