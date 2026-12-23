"""Baut aus neuigkeiten/<version>.json die Projektseite für GitHub Pages: latest.json (für den Update-Hinweis),
index.html und notizen.md (Text der Release). Aufruf: python werkzeuge/veroeffentlichen.py 0.1.0 seite/"""
import html, json, re, sys
from pathlib import Path

REPO = "Palmstroemen/Photovoting"
v, ziel = sys.argv[1], Path(sys.argv[2])
ziel.mkdir(parents=True, exist_ok=True)
tupel = lambda s: tuple(int(x) for x in re.findall(r"\d+", s)[:3])
alle = sorted(((tupel(p.stem), p) for p in Path("neuigkeiten").glob("*.json")), reverse=True)
alle = [(t, p) for t, p in alle if t <= tupel(v)]
n = json.loads(Path(f"neuigkeiten/{v}.json").read_text(encoding="utf-8"))
tickets = {}
for _, p in reversed(alle):                     # alle erledigten Tickets bis zu dieser Version
    for nr, ver in json.loads(p.read_text(encoding="utf-8")).get("tickets", {}).items():
        tickets[str(nr)] = ver
seite = f"https://github.com/{REPO}/releases/tag/v{v}"
latest = dict(version=v, datum=n["datum"], neu=n["neu"], tickets=tickets, seite=seite)
(ziel / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8")

md = [f"## Was ist neu in {v}", ""] + [f"- {x}" for x in n["neu"]["de"]] + ["", "## What's new", ""] + \
     [f"- {x}" for x in n["neu"]["en"]] + ["", "### Aktualisieren / Update", "", "```bash",
     "docker compose pull && docker compose up -d", "```"]
(ziel / "notizen.md").write_text("\n".join(md) + "\n", encoding="utf-8")

# Projektseite: Vorlage aus webseite/ kopieren, Version und „Was ist neu“ einsetzen
import shutil
from datetime import date
shutil.copytree("webseite", ziel, dirs_exist_ok=True)
tag = date.fromisoformat(n["datum"])
MONATE = "January February March April May June July August September October November December".split()
MONATE_DE = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
liste = lambda xs: "<ul>" + "".join(f"<li>{html.escape(x)}</li>" for x in xs) + "</ul>"
werte = {"{{VERSION}}": html.escape(v), "{{NEU_DE}}": liste(n["neu"]["de"]), "{{NEU_EN}}": liste(n["neu"]["en"])}
for seite_datei in ziel.rglob("*.html"):
    t = seite_datei.read_text(encoding="utf-8")
    datum = f"{tag.day}. {MONATE_DE[tag.month - 1]} {tag.year}" if "/en/" not in str(seite_datei) else f"{tag.day} {MONATE[tag.month - 1]} {tag.year}"
    for a, b in {**werte, "{{DATUM}}": datum}.items():
        t = t.replace(a, b)
    seite_datei.write_text(t, encoding="utf-8")
print("Seite gebaut:", sorted(str(p.relative_to(ziel)) for p in ziel.rglob("*") if p.is_file()), "| erledigte Tickets:", len(tickets))
