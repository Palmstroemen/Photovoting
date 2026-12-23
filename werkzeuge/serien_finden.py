"""Nur lesend: Ordner mit den meisten Serien (höchstens 10 s auseinander) aus dem Katalog.
Mit --gemischt nur Paare aus verschiedenen Quellen (zwei Geräte fotografieren gleichzeitig)."""
import sqlite3, sys
from collections import Counter, defaultdict
from datetime import datetime
from photovoting.server import _quelle

c = sqlite3.connect("file:/daten/photovoting.db?mode=ro", uri=True)
ordner = defaultdict(list)
for pfad, auf, art, kamera in c.execute("SELECT pfad, aufnahme, art, kamera FROM dateien WHERE kennung IS NOT NULL AND aufnahme IS NOT NULL"):
    if art != "bild" or "/~ Rest" in pfad:
        continue
    o, name = pfad.rsplit("/", 1)
    ordner[o].append((auf, _quelle(name, kamera)))
z = Counter()
for o, l in ordner.items():
    l.sort()
    for (a, q), (b, r) in zip(l, l[1:]):
        gemischt = "--gemischt" in sys.argv
        if (q != r if gemischt else q == r) and abs((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()) <= 10:
            z[o] += 1
for o, n in z.most_common(int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 10):
    print(n, len(ordner[o]), o)
print("Ordner mit Serien:", len(z), "Serienpaare gesamt:", sum(z.values()))
