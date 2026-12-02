"""Physical positions shared by the five-page worksheet and its reader."""

MARKERS = ((10, 10), (200, 10), (10, 287), (200, 287))
ALPHABETS = (
    "abcdefghijklmnñopqrstuvwxyzáéíóúü",
    "ABCDEFGHIJKLMNÑOPQRSTUVWXYZÁÉÍÓÚÜ",
    "0123456789.,;:¿?¡!()[]+-=/%«»\"'@#&*_",
)
JOINS = "la le li lo lu ma me mi mo mu br pr tr ch ll rr".split()
WORDS = "casa camino mañana pequeño lluvia trabajo escribir".split()


def worksheet_cells(page):
    """Yield kind, label, and (left, bottom, width, height) in A4 mm."""
    if page <= 3:
        for index, char in enumerate(ALPHABETS[page-1]):
            col, row = index % 2, index // 2
            for variant in range(4):
                yield "caracter", char, (27+col*92+variant*17, 224-row*10, 16, 9)
    elif page == 4:
        for index, label in enumerate(JOINS):
            yield "union", label, (15+index%8*22.5, 208-index//8*26, 21, 12)
        for index, label in enumerate(WORDS):
            yield "palabra", label, (15+index%4*45, 154-index//4*28, 43, 13)
    else:
        for row, char in enumerate("PEI"):
            for variant in range(7):
                yield "caracter", char, (32+variant*23, 217-row*21, 19, 13)
