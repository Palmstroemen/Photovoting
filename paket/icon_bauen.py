"""Programmsymbol (wie favicon.svg) als PNG zeichnen: paket/icon.png (512 px) und photovoting/web/icon-64.png."""
from pathlib import Path
from PIL import Image, ImageDraw

HIER = Path(__file__).resolve().parent
S = 512
f = S / 64


def verlauf(w, h, a, b, schraeg=True):
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            t = ((x / w + y / h) / 2) if schraeg else y / h
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return im


def maske(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


bild = Image.new("RGBA", (S, S), (0, 0, 0, 0))
bild.paste(verlauf(S, S, (0x3a, 0x2f, 0x4a), (0x15, 0x12, 0x1b)), (0, 0), maske(S, S, int(14 * f)))
w, h = int(42 * f), int(32 * f)
rahmen = verlauf(w, h, (0xf6, 0xc7, 0x6a), (0xe0, 0x8a, 0x3c), schraeg=False)
bild.paste(rahmen, (int(11 * f), int(14 * f)), maske(w, h, int(5 * f)))
d = ImageDraw.Draw(bild)
d.ellipse([(18 * f, 20 * f), (26 * f, 28 * f)], fill="#fff7e6")
d.polygon([(p[0] * f, p[1] * f) for p in [(11, 41), (25, 29), (34, 37), (41, 31), (53, 41), (51, 45), (13, 45)]],
          fill=(0x9a, 0x4f, 0x2a, 220))
# Herz
import math
def herz(skala):
    pkt = []
    for k in range(240):
        t = 2 * math.pi * k / 240
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pkt.append(((48 + x * skala) * f, (45 + y * skala) * f))
    return pkt


d.polygon(herz(0.74), fill="#15121b")     # dunkler Rand
d.polygon(herz(0.62), fill="#e5486a")
bild.save(HIER / "icon.png")
bild.resize((64, 64), Image.LANCZOS).save(HIER.parent / "photovoting" / "web" / "icon-64.png")
print("ok")
