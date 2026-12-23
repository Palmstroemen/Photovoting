"""Testet Löschvorschläge (Wisch nach unten) gegen eine Test-Instanz mit DB-Kopie.
Aufruf: python vorschlag_test.py ws://localhost:8086/ws Ordnerpfad"""
import asyncio, json, sys
import aiohttp

URL, PFAD = sys.argv[1], sys.argv[2]
SPIELER = [("t-alex", "Alex"), ("t-bea", "Bea"), ("t-chris", "Chris")]


async def main():
    s = aiohttp.ClientSession()
    ws, zust = {}, {}
    for k, name in SPIELER:
        w = await s.ws_connect(URL)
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
    z = zust["t-alex"]; print("Modus:", z["modus"], "Bild", z["position"], z["item"]["art"])
    # Bild 1: Bea und Chris schlagen Löschen vor
    await senden(ws["t-bea"], typ="stimme", wert=-2); await senden(ws["t-chris"], typ="stimme", wert=-2)
    await asyncio.sleep(1)
    print("Spielleiter sieht:", zust["t-alex"]["ich"].get("loeschvorschlaege"), "| Bea sieht:", zust["t-bea"]["ich"].get("loeschvorschlaege"))
    erstes = zust["t-alex"]["item"]["sha"]
    await senden(L, typ="weiter"); await asyncio.sleep(1.5)
    # Bild 2: nur Bea
    await senden(ws["t-bea"], typ="stimme", wert=-2); await asyncio.sleep(0.5)
    zweites = zust["t-alex"]["item"]["sha"]
    await senden(L, typ="halten"); await asyncio.sleep(0.5)
    await senden(L, typ="beenden"); await asyncio.sleep(1.5)
    e = zust["t-alex"]["ende"]
    print("Ende-Vorschläge:", [(v["sha"][:8], v["wer"]) for v in e["vorschlaege"]])
    assert [v["sha"] for v in e["vorschlaege"]] == [erstes, zweites], "Reihenfolge/Inhalt falsch"
    await senden(ws["t-bea"], typ="aussortieren", sha=erstes); await asyncio.sleep(0.6)   # darf nicht: kein Spielleiter
    print("Nach Versuch von Bea:", [(v.get("weg"), v.get("behalten")) for v in zust["t-alex"]["ende"]["vorschlaege"]])
    await senden(L, typ="aussortieren", sha=erstes); await asyncio.sleep(0.6)
    await senden(L, typ="aussortieren", sha=zweites, behalten=True); await asyncio.sleep(0.6)
    print("Nach Entscheidung:", [(v.get("weg"), v.get("behalten")) for v in zust["t-alex"]["ende"]["vorschlaege"]])
    await s.close()

asyncio.run(main())
