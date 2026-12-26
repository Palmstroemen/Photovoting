"""Testet Löschwünsche (auch vom Spielleiter) und die Nachlese gegen eine Test-Instanz mit DB-Kopie.
Aufruf: python nachlese_test.py http://localhost:8086 Ordnerpfad"""
import asyncio, json, sys
import aiohttp

BASIS, PFAD = sys.argv[1].rstrip("/"), sys.argv[2]
SPIELER = [("t-alex", "Alex"), ("t-bea", "Bea"), ("t-chris", "Chris")]


async def main():
    s = aiohttp.ClientSession()
    ws, zust = {}, {}
    for k, name in SPIELER:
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
    L = ws["t-alex"]
    senden = lambda w, **m: w.send_str(json.dumps(m))
    if zust["t-alex"]["modus"] != "auswahl":
        await senden(L, typ="stopp"); await asyncio.sleep(1)
    await senden(L, typ="waehlen", pfad=PFAD); await asyncio.sleep(1)
    await senden(L, typ="spielmodus", modus="gemuetlich"); await asyncio.sleep(0.3)
    await senden(L, typ="einstellungen", dauer=60); await asyncio.sleep(0.3)
    await senden(L, typ="start", fortsetzen=False); await asyncio.sleep(5)
    shas = []
    # Bild 1: Spielleiter und Bea wollen löschen (beim Spielleiter jetzt nur noch ein Wunsch, kein Aussortieren)
    shas.append(zust["t-alex"]["item"]["sha"])
    await senden(L, typ="stimme", wert=-2); await senden(ws["t-bea"], typ="stimme", wert=-2)
    await asyncio.sleep(1)
    print("Bild 1 nach Spielleiter-Wunsch noch gezeigt:", zust["t-alex"]["item"]["sha"] == shas[0],
          "| Spielleiter sieht Wünsche von:", zust["t-alex"]["ich"].get("loeschvorschlaege"))
    await senden(L, typ="weiter"); await asyncio.sleep(1.5)
    # Bild 2: nur Bea, dazu Liebling von Chris und Markierung
    shas.append(zust["t-alex"]["item"]["sha"])
    await senden(ws["t-bea"], typ="stimme", wert=-2); await senden(ws["t-chris"], typ="stimme", wert=2)
    if not zust["t-alex"]["item"].get("markiert"):
        await senden(L, typ="markieren")
    await asyncio.sleep(1)
    await senden(L, typ="weiter"); await asyncio.sleep(1.5)
    # Bild 3: Bea und Chris (Serien überspringen – dort gelten die Serien-Stimmen)
    while zust["t-alex"]["item"]["art"] == "serie":
        print("überspringe Serie"); await senden(L, typ="weiter"); await asyncio.sleep(1.5)
    shas.append(zust["t-alex"]["item"]["sha"])
    await senden(ws["t-bea"], typ="stimme", wert=-2); await senden(ws["t-chris"], typ="stimme", wert=-2)
    await asyncio.sleep(1)
    await senden(L, typ="halten"); await asyncio.sleep(0.5)
    await senden(L, typ="beenden"); await asyncio.sleep(1.5)
    e = zust["t-alex"]["ende"]
    print("Ende: Wünsche", len(e["vorschlaege"]), "markiert", len(e["markiert"]), "| Adresse", zust["t-alex"].get("adresse"))
    # Nachlese
    async with s.get(BASIS + "/nachlese/daten") as r:
        d = await r.json()
    by = {b["sha"]: b for b in d["bilder"]}
    for i, sha in enumerate(shas):
        b = by[sha]
        print(f"Bild {i+1}: Wünsche", sorted(x["person"] for x in b["stimmen"] if x["wert"] == -2),
              "markiert" if b["markiert"] else "", "aussortiert" if b["aussortiert"] else "")
    async def aktion(**m):
        async with s.post(BASIS + "/nachlese/aktion", json=m) as r:
            return await r.json()
    print("Löschen 1:", (await aktion(sha=shas[0], aktion="loeschen"))["ok"])
    print("Behalten 3:", (await aktion(sha=shas[2], aktion="behalten", an=True))["ok"])
    print("Markierung 2 weg:", (await aktion(sha=shas[1], aktion="markieren", an=False))["ok"])
    print("Notiz 2:", (await aktion(sha=shas[1], aktion="notiz", text="Test-Notiz aus der Nachlese"))["ok"])
    print("Unsinn:", await aktion(sha=shas[1], aktion="explodieren"))
    async with s.post(BASIS + "/nachlese/aktion", data="sha=x&aktion=loeschen") as r:
        print("Formular statt JSON abgewiesen:", r.status)
    async with s.get(BASIS + "/nachlese/daten") as r:
        by = {b["sha"]: b for b in (await r.json())["bilder"]}
    print("Danach 1:", by[shas[0]]["aussortiert"], "| 3 behalten:", bool(by[shas[2]]["behalten"]),
          "| 2 markiert:", by[shas[1]]["markiert"], "| 2 Notiz:", by[shas[1]]["notiz"]["text"])
    b1 = by[shas[0]]
    async with s.get(BASIS + b1["gross"]) as r:
        print("Großes Bild des aussortierten Fotos:", r.status, r.content_type)
    print("Zurückholen 1:", (await aktion(sha=shas[0], aktion="zurueckholen"))["ok"])
    async with s.get(BASIS + "/nachlese/daten") as r:
        by = {b["sha"]: b for b in (await r.json())["bilder"]}
    print("1 wieder da:", by[shas[0]]["aussortiert"] is None)
    print("SHAS", " ".join(shas))
    for w in ws.values():
        await w.close()
    await s.close()

asyncio.run(main())
