"""Isolated vector handwriting PDF generator based on user glyph libraries."""
from dataclasses import dataclass
import io
import math
import random
from typing import Any
import unicodedata


class MissingGlyphError(ValueError):
    def __init__(self, missing_chars: list[str]):
        self.missing_chars = missing_chars
        chars_label = ", ".join(repr(c) for c in missing_chars)
        super().__init__(f"Faltan muestras válidas en la biblioteca para: {chars_label}")


@dataclass(frozen=True)
class MarginSettings:
    top: float = 22.0
    bottom: float = 10.0
    left: float = 25.0
    right: float = 10.0


@dataclass(frozen=True)
class DocumentOptions:
    size_pt: float = 15.0
    ink: str = "black"
    spacing_mm: float = 10.0
    margins_odd: MarginSettings = MarginSettings(22.0, 10.0, 25.0, 10.0)
    margins_even: MarginSettings = MarginSettings(22.0, 10.0, 10.0, 25.0)
    seed: int = 24
    thin: bool = True
    word_spacing_factor: float = 1.0
    letter_spacing_factor: float = 1.0


class VectorHandwritingWriter:
    def __init__(self, canvas_obj: Any, records: list[dict[str, Any]], options: DocumentOptions):
        self.c = canvas_obj
        self.size = options.size_pt
        self.xh = self.size * 0.54
        self.thin = options.thin
        self.letter_gap = self.size * 0.018 * options.letter_spacing_factor
        self.rng = random.Random(options.seed)
        self.queues: dict[str, list[dict[str, Any]]] = {}
        self.previous: dict[str, str] = {}
        self.forms: set[str] = set()
        self.bank: dict[str, list[dict[str, Any]]] = {}
        self.words: dict[str, list[dict[str, Any]]] = {}
        self.joins: dict[str, list[dict[str, Any]]] = {}
        self.ink_rgb = (0.08, 0.24, 0.57) if options.ink == "blue" else (0.08, 0.08, 0.08)

        for rec in records:
            if not rec.get("habilitada", True):
                continue
            kind = rec.get("tipo", "caracter")
            target = (
                self.bank
                if kind == "caracter"
                else self.words
                if kind == "palabra"
                else self.joins
                if kind == "union"
                else None
            )
            if target is not None and rec.get("texto"):
                target.setdefault(rec["texto"], []).append(rec)

        for ch in "PEI":
            p5 = [r for r in self.bank.get(ch, []) if r.get("ficha") == 5]
            if p5:
                self.bank[ch] = p5

        self.global_scale = self._compute_global_scale()

    def _compute_global_scale(self) -> float | None:
        xheights: list[float] = []
        norm_heights: list[float] = []
        for ch, recs in self.bank.items():
            up, down = self.proportions(ch)
            span = max(0.1, up + down)
            for rec in recs:
                orig = rec.get("paths_original") or rec.get("paths") or []
                ys = [pt[1] for loop in orig for pt in loop]
                if len(ys) < 3:
                    continue
                h_px = max(ys) - min(ys)
                if h_px <= 1e-3:
                    continue
                if ch in "acemnorsuvwxz":
                    xheights.append(h_px)
                norm_heights.append(h_px / span)
        samples = xheights or norm_heights
        if not samples:
            return None
        samples.sort()
        med = samples[len(samples) // 2]
        return self.xh / max(1e-3, med)

    def _pick(self, key: str, bank: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        candidates = bank[key]
        if not self.queues.get(key):
            q = list(candidates)
            self.rng.shuffle(q)
            if len(q) > 1 and q[-1]["id"] == self.previous.get(key):
                q[0], q[-1] = q[-1], q[0]
            self.queues[key] = q
        rec = self.queues[key].pop()
        self.previous[key] = rec["id"]
        return rec

    @staticmethod
    def proportions(ch: str) -> tuple[float, float]:
        base = unicodedata.normalize("NFD", ch)[0]
        up = 1.65 if base.isupper() or base in "bdhkl" else 1.55 if base in "it" else 1.50 if base == "f" else 1.0
        down = 0.65 if base in "gpqjy" else 0.25 if base == "f" else 0.0
        if base == "j":
            up = 1.45
        if len(unicodedata.normalize("NFD", ch)) > 1:
            up += 0.4
        if ch in ".,":
            up = 0.16
            down = 0.30 if ch == "," else 0.0
        if ch in "()[]!?¿¡":
            up = 1.65
        if ch in ":;":
            up = 0.8
            down = 0.25 if ch == ";" else 0.0
        if ch in "-_=+":
            up = 0.55
        if ch.isdigit():
            up = 1.55
        return up, down

    def _item(self, text: str, bank: dict[str, list[dict[str, Any]]]):
        rec = self._pick(text, bank)
        orig_paths = rec.get("paths_original") or rec.get("paths") or []
        paths = (rec.get("paths") if self.thin else orig_paths) or orig_paths
        pts = [pt for contour in orig_paths for pt in contour]
        if not pts:
            raise MissingGlyphError([text])
        xs, ys = zip(*pts)
        bbox = [min(xs), min(ys), max(xs), max(ys)]
        box_h = max(1e-3, bbox[3] - bbox[1])
        up = max(self.proportions(ch)[0] for ch in text)
        down = max(self.proportions(ch)[1] for ch in text)
        scale = self.global_scale if self.global_scale is not None else (self.xh * (up + down) / box_h)
        width = (bbox[2] - bbox[0]) * scale
        total_h = box_h * scale
        ascent = total_h if down == 0 else total_h * (up / (up + down))
        return rec, paths, bbox, scale, width, ascent

    def word(self, text: str) -> list[tuple[Any, ...]]:
        if text in self.words:
            return [self._item(text, self.words)]
        lead_punct = "¿¡([{\"«"
        trail_punct = ".,;:!?)]}\"»"
        i_lead = 0
        while i_lead < len(text) and text[i_lead] in lead_punct:
            i_lead += 1
        i_trail = len(text)
        while i_trail > i_lead and text[i_trail - 1] in trail_punct:
            i_trail -= 1
        core = text[i_lead:i_trail]
        if core and core in self.words and (i_lead > 0 or i_trail < len(text)):
            bits: list[tuple[Any, ...]] = []
            for ch in text[:i_lead]:
                bits.extend(self.word(ch))
            bits.append(self._item(core, self.words))
            for ch in text[i_trail:]:
                bits.extend(self.word(ch))
            return bits
        bits: list[tuple[Any, ...]] = []
        missing: list[str] = []
        i = 0
        while i < len(text):
            pair = text[i : i + 2]
            if pair in self.joins:
                bits.append(self._item(pair, self.joins))
                i += 2
                continue
            ch = text[i]
            if ch in ("₂", "°"):
                base_key = "2" if ch == "₂" else "o"
                if base_key not in self.bank:
                    missing.append(ch)
                else:
                    item = list(self._item(base_key, self.bank))
                    factor = 0.60 if ch == "₂" else 0.37
                    item[3] *= factor
                    item[4] *= factor
                    item[5] = item[5] * factor + (-self.xh * 0.32 if ch == "₂" else self.xh * 0.85)
                    bits.append(tuple(item))
            elif ch in self.bank:
                bits.append(self._item(ch, self.bank))
            else:
                missing.append(ch)
            i += 1
        if missing:
            raise MissingGlyphError(sorted(set(missing)))
        return bits

    def width(self, bits: list[tuple[Any, ...]]) -> float:
        return sum(b[4] for b in bits) + max(0, len(bits) - 1) * self.letter_gap

    @staticmethod
    def _inset_loop(loop: list[list[float]], amount: float = 0.12) -> list[tuple[float, float]]:
        n = len(loop)
        if n < 3 or amount <= 0:
            return [(pt[0], pt[1]) for pt in loop]
        xs = [pt[0] for pt in loop]
        ys = [pt[1] for pt in loop]
        if max(xs) - min(xs) < 6.0 or max(ys) - min(ys) < 6.0:
            return [(pt[0], pt[1]) for pt in loop]
        out: list[tuple[float, float]] = []
        for i in range(n):
            px, py = loop[(i - 1) % n]
            cx, cy = loop[i]
            nx, ny = loop[(i + 1) % n]
            dx, dy = nx - px, ny - py
            ln = math.hypot(dx, dy)
            if ln < 1e-6:
                out.append((cx, cy))
            else:
                out.append((cx - (dy / ln) * amount, cy + (dx / ln) * amount))
        return out

    def draw(self, bits: list[tuple[Any, ...]], x: float, baseline: float) -> None:
        r_col, g_col, b_col = self.ink_rgb
        for rec, paths, bb, scale, width, up in bits:
            c = self.c
            form_name = f"sample_{rec['id']}"
            if form_name not in self.forms:
                c.beginForm(form_name, 0, 0, rec.get("width", 100), rec.get("height", 100))
                p = c.beginPath()
                for raw_loop in paths:
                    if len(raw_loop) < 3:
                        continue
                    loop = self._inset_loop(raw_loop, 0.12) if self.thin else raw_loop
                    cur = ((loop[-1][0] + loop[0][0]) / 2.0, (loop[-1][1] + loop[0][1]) / 2.0)
                    p.moveTo(*cur)
                    for j, pt in enumerate(loop):
                        nxt = loop[(j + 1) % len(loop)]
                        end = ((pt[0] + nxt[0]) / 2.0, (pt[1] + nxt[1]) / 2.0)
                        p.curveTo(
                            cur[0] + (2.0 / 3.0) * (pt[0] - cur[0]),
                            cur[1] + (2.0 / 3.0) * (pt[1] - cur[1]),
                            end[0] + (2.0 / 3.0) * (pt[0] - end[0]),
                            end[1] + (2.0 / 3.0) * (pt[1] - end[1]),
                            *end,
                        )
                        cur = end
                    p.close()
                c.setFillColorRGB(r_col, g_col, b_col)
                c.drawPath(p, stroke=0, fill=1, fillMode=0)
                c.endForm()
                self.forms.add(form_name)

            c.saveState()
            c.translate(x, baseline + up)
            c.scale(scale, -scale)
            c.translate(-bb[0], -bb[1])
            c.doForm(form_name)
            c.restoreState()
            x += width + self.letter_gap


def _parse_blocks(raw_text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    for para in raw_text.strip().split("\n\n"):
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        if not lines:
            continue
        first = lines[0]
        stripped_num = first.rstrip(".)")
        if stripped_num.isdigit() and len(lines) > 1:
            blocks.append(("numero", first))
            blocks.append(("parrafo", " ".join(lines[1:])))
        elif stripped_num.isdigit():
            blocks.append(("numero", first))
        else:
            blocks.append(("parrafo", " ".join(lines)))
    return blocks


def _split_long_token(writer: VectorHandwritingWriter, token: str, max_width: float) -> list[tuple[str, list[tuple[Any, ...]], float]]:
    bits = writer.word(token)
    wi = writer.width(bits)
    if wi <= max_width or len(token) <= 1:
        return [(token, bits, wi)]
    chunks: list[tuple[str, list[tuple[Any, ...]], float]] = []
    start = 0
    while start < len(token):
        end = len(token)
        while end > start + 1:
            part = token[start:end]
            part_bits = writer.word(part)
            part_w = writer.width(part_bits)
            if part_w <= max_width:
                chunks.append((part, part_bits, part_w))
                break
            end -= 1
        else:
            part = token[start : start + 1]
            part_bits = writer.word(part)
            chunks.append((part, part_bits, writer.width(part_bits)))
            end = start + 1
        start = end
    return chunks


def render_handwriting_pdf(
    records: list[dict[str, Any]],
    text: str,
    options: DocumentOptions,
    *,
    title: str = "InstaWriter",
) -> tuple[bytes, int]:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas
    except ImportError as exc:
        raise RuntimeError("missing_reportlab") from exc

    blocks = _parse_blocks(text)
    if not blocks:
        raise ValueError("El texto no contiene palabras.")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(title)
    c.setAuthor("InstaWriter")
    writer = VectorHandwritingWriter(c, records, options)
    page_w, page_h = A4
    word_space = (options.size_pt / 3.0) * options.word_spacing_factor

    # Pre-shape all words once to surface any missing characters before drawing.
    missing_all: set[str] = set()
    shaped_blocks: list[tuple[str, list[tuple[str, list[tuple[Any, ...]], float]]]] = []
    for kind, block_text in blocks:
        tokens: list[tuple[str, list[tuple[Any, ...]], float]] = []
        for token in block_text.split():
            try:
                bits = writer.word(token)
                tokens.append((token, bits, writer.width(bits)))
            except MissingGlyphError as exc:
                missing_all.update(exc.missing_chars)
        shaped_blocks.append((kind, tokens))
    if missing_all:
        raise MissingGlyphError(sorted(missing_all))

    page = 1
    def page_bounds(p_num: int) -> tuple[float, float, float, float]:
        m = options.margins_odd if p_num % 2 == 1 else options.margins_even
        usable_w = max(20.0 * mm, page_w - (m.left + m.right) * mm)
        return m.top, 297.0 - m.bottom, m.left * mm, usable_w

    top_mm, bottom_mm, left_pt, usable_w_pt = page_bounds(page)
    base_mm = top_mm + options.size_pt * 25.4 / 72.0

    for bi, (kind, raw_tokens) in enumerate(shaped_blocks):
        tokens: list[tuple[str, list[tuple[Any, ...]], float]] = []
        for tok, bits, wi in raw_tokens:
            if wi > usable_w_pt:
                tokens.extend(_split_long_token(writer, tok, usable_w_pt))
            else:
                tokens.append((tok, bits, wi))

        idx = 0
        while idx < len(tokens):
            row = []
            row_w = 0.0
            end = idx
            while end < len(tokens):
                tok, bits, wi = tokens[end]
                prospective = row_w + (word_space if row else 0.0) + wi
                if row and prospective > usable_w_pt:
                    break
                row.append((tok, bits, wi))
                row_w = prospective
                end += 1

            row_bits = [b for _, bs, _ in row for b in bs]
            desc_mm = max(0.0, max((b[2][3] - b[2][1]) * b[3] - b[5] for b in row_bits) / mm)
            if base_mm + desc_mm > bottom_mm:
                c.showPage()
                page += 1
                top_mm, bottom_mm, left_pt, usable_w_pt = page_bounds(page)
                base_mm = top_mm + options.size_pt * 25.4 / 72.0
                continue

            x = left_pt
            baseline_pt = page_h - base_mm * mm
            for _, bs, wi in row:
                writer.draw(bs, x, baseline_pt)
                x += wi + word_space

            idx = end
            if idx < len(tokens):
                base_mm += options.spacing_mm

        if bi + 1 < len(shaped_blocks):
            next_is_number = shaped_blocks[bi + 1][0] == "numero"
            # Paragraph break = 2x line spacing; before exercise number = 3x line spacing.
            gap_mult = 3.0 if next_is_number else (1.0 if kind == "numero" else 2.0)
            base_mm += options.spacing_mm * gap_mult

    c.save()
    return buf.getvalue(), page
