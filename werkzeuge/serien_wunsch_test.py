"""Testet, dass das Serien-Duell nichts mehr aussortiert, sondern Löschwünsche für die Nachlese sammelt.
Nur gegen eine Test-Instanz mit Kopie der Datenbank!
Aufruf: python serien_wunsch_test.py http://localhost:8086 Ordnerpfad"""
import asyncio, json, sys
import aiohttp

BASIS, PFAD = sys.argv[1].rstrip("/"), sys.argv[2]


async def main():
    s = aiohttp.ClientSession()
    ws, zust = {}, {}
    for k, name in [("t-alex", "Alex"), ("t-bea", "Bea")]:
        w = await s.ws_connect(BASIS.replace("http", "ws") + "/ws")
        await w.send_str(json.dumps(dict(typ="hallo", rolle="handy", kennung=k, seite="test")))
        await w.send_str(json.dumps(dict(typ="name", name=name, kennung=k)))
        ws[k] = w
        await asyncio.sleep(0.3)

    async def lesen(k):
        async for m in ws[k]:
            d = json.loads(m.data)
            if d.get("typ") == "zustand":
                zust[k] = d
    for k in ws:
        asyncio.create_task(lesen(k))
    await asyncio.sleep(1)
    an = lambda w, **m: ws[w].send_str(json.dumps(m))
    if zust["t-alex"]["modus"] != "auswahl":
        await an("t-alex", typ="stopp"); await asyncio.sleep(1)
    await an("t-alex", typ="waehlen", pfad=PFAD); await asyncio.sleep(1.5)
    await an("t-alex", typ="spielmodus", modus="gemuetlich")
    await an("t-alex", typ="einstellungen", serie_ohne_herz="fragen", quiz_alle=0)
    await an("t-alex", typ="start", fortsetzen=False); await asyncio.sleep(4.5)
    for _ in range(80):
        if zust["t-bea"]["item"]["art"] == "serie" and len(zust["t-bea"]["item"]["mitglieder"]) >= 3:
            break
        await an("t-alex", typ="weiter"); await asyncio.sleep(0.3)
    it = zust["t-bea"]["item"]
    assert it["art"] == "serie" and len(it["mitglieder"]) >= 3, "keine Serie mit 3 Bildern gefunden"
    m = [x["sha"] for x in it["mitglieder"]]
    print("Serie mit", len(m), "Bildern an Position", zust["t-bea"]["position"])
    # Bild 1: beide ❤ (Krone). Bild 2: beide weg (einstimmig). Bild 3: nur Bea weg. Rest: ohne Herz.
    for k in ws:
        await an(k, typ="serie_stimme", sha=m[0], wert=2)
        await an(k, typ="serie_stimme", sha=m[1], wert=-1)
    await an("t-bea", typ="serie_stimme", sha=m[2], wert=-1)
    await an("t-alex", typ="serie_stimme", sha=m[2], wert=-1)   # Alex überlegt es sich anders …
    await an("t-alex", typ="serie_stimme", sha=m[2], wert=0)    # … und nimmt es zurück
    await asyncio.sleep(0.5)
    for k in ws:
        await an(k, typ="serie_fertig", fertig=True)
    await asyncio.sleep(0.8)
    e = zust["t-bea"]["serie"]["ergebnis"]
    print("Krone ok:", e["krone"] == m[0], "| einstimmig weg:", e["weg"] == [m[1]],
          "| ohne Herz:", len(e["ohne_herz"]), "| offen:", e["offen"])
    await an("t-alex", typ="serie_entscheidung", wahl="vorschlagen"); await asyncio.sleep(0.5)
    print("Entscheidung:", zust["t-bea"]["serie"]["ergebnis"]["entscheidung"])
    await asyncio.sleep(3.5)
    await an("t-alex", typ="halten"); await asyncio.sleep(0.4)
    await an("t-alex", typ="beenden"); await asyncio.sleep(1.2)
    vs = {v["sha"]: sorted(v["wer"]) for v in zust["t-alex"]["ende"]["vorschlaege"]}
    print("Ende – Wünsche bei Bild 2:", vs.get(m[1]), "| Bild 3:", vs.get(m[2]), "| Krone:", vs.get(m[0]))
    print("Ohne-Herz-Bilder mit Wunsch vom Spielleiter:", [vs.get(x) for x in e["ohne_herz"]])
    daten = await (await s.get(BASIS + "/nachlese/daten")).json()
    nl = {b["sha"]: b for b in daten["bilder"]}
    for nr, sha in enumerate(m, 1):
        b = nl.get(sha)
        print(f"Nachlese Bild {nr}:", None if not b else
              dict(wuensche=sorted(x["person"] for x in b["stimmen"] if x["wert"] == -2),
                   herzen=sorted(x["person"] for x in b["stimmen"] if x["wert"] == 2), aussortiert=b["aussortiert"]))
    await s.close()

asyncio.run(main())
