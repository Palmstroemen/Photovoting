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

punkte = lambda xs: "".join(f"<li>{html.escape(x)}</li>" for x in xs)
(ziel / "index.html").write_text(f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Photovoting</title>
<style>body{{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;line-height:1.55;
background:#15141a;color:#eee}}a{{color:#ffd54a}}code,pre{{background:#000;padding:2px 6px;border-radius:6px}}
pre{{padding:12px;overflow-x:auto}}h1{{font-weight:500}}small{{color:#aaa}}</style></head><body>
<h1>📺 Photovoting</h1>
<p>Familien-Diaschau am Fernseher: Fotos und Videos vom NAS, alle bewerten mit dem Handy – mit Spielmodus, Quiz
und Serien-Duell.<br><small>Family slideshow on the TV: everyone rates photos and videos with their phone.</small></p>
<h2>Version {html.escape(v)} <small>({html.escape(n["datum"])})</small></h2>
<ul>{punkte(n["neu"]["de"])}</ul>
<h2>Installieren</h2>
<pre>git clone https://github.com/{REPO}.git photovoting && cd photovoting
cp .env.beispiel .env   # NAS-Zugang und Ordner eintragen
docker compose up -d</pre>
<p>Aktualisieren: <code>docker compose pull &amp;&amp; docker compose up -d</code></p>
<p><a href="https://github.com/{REPO}">Code und Anleitung auf GitHub</a> ·
<a href="https://github.com/{REPO}/releases">Alle Versionen</a></p>
</body></html>
""", encoding="utf-8")
print("Seite gebaut:", sorted(p.name for p in ziel.iterdir()), "| erledigte Tickets:", len(tickets))
