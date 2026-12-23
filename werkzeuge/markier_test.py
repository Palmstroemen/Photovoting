"""Testet „noch zu bearbeiten“ (Spielleiter tippt oben Mitte) gegen eine Test-Instanz mit DB-Kopie.
Aufruf: python markier_test.py ws://localhost:8086/ws Ordnerpfad"""
import asyncio, json, sys
import aiohttp

URL, PFAD = sys.argv[1], sys.argv[2]
SPIELER = [("t-alex", "Alex"), ("t-bea", "Bea")]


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
    L, B = ws["t-alex"], ws["t-bea"]
    senden = lambda w, **m: w.send_str(json.dumps(m))
    if zust["t-alex"]["modus"] != "auswahl":
        await senden(L, typ="stopp"); await asyncio.sleep(1)
    await senden(L, typ="waehlen", pfad=PFAD); await asyncio.sleep(1)
    await senden(L, typ="spielmodus", modus="gemuetlich"); await asyncio.sleep(0.3)
    await senden(L, typ="einstellungen", dauer=60); await asyncio.sleep(0.3)
    await senden(L, typ="start", fortsetzen=False); await asyncio.sleep(5)
    it = zust["t-alex"]["item"]; print("Bild 1:", it["art"], "markiert:", it.get("markiert"))
    await senden(B, typ="markieren"); await asyncio.sleep(0.6)
    print("Nach Versuch von Bea (kein Spielleiter):", zust["t-alex"]["item"].get("markiert"))
    await senden(L, typ="markieren"); await asyncio.sleep(0.6)
    erstes = zust["t-alex"]["item"]["sha"]
    print("Nach Alex:", zust["t-alex"]["item"].get("markiert"), "| Bea sieht:", zust["t-bea"]["item"].get("markiert"))
    await senden(L, typ="weiter"); await asyncio.sleep(1.5)
    await senden(L, typ="markieren"); await asyncio.sleep(0.5)
    await senden(L, typ="markieren"); await asyncio.sleep(0.5)    # zweimal = wieder aus
    print("Bild 2 nach 2× tippen:", zust["t-alex"]["item"].get("markiert"))
    await senden(L, typ="zurueck"); await asyncio.sleep(1.5)
    print("Zurück auf Bild 1, noch markiert:", zust["t-alex"]["item"].get("markiert"), zust["t-alex"]["item"]["sha"] == erstes)
    await senden(L, typ="halten"); await asyncio.sleep(0.5)
    await senden(L, typ="beenden"); await asyncio.sleep(1.5)
    e = zust["t-alex"]["ende"]
    print("Ende-Liste:", [(v["sha"][:8], v.get("an"), v["notiz"]) for v in e["markiert"]])
    assert [v["sha"] for v in e["markiert"]] == [erstes]
    await senden(L, typ="markieren", sha=erstes, an=False); await asyncio.sleep(0.6)
    print("Nach Aufheben:", [v.get("an") for v in zust["t-alex"]["ende"]["markiert"]])
    await senden(L, typ="markieren", sha=erstes, an=True); await asyncio.sleep(0.6)
    print("Nach Wieder markieren:", [v.get("an") for v in zust["t-alex"]["ende"]["markiert"]])
    print("ERSTES", erstes)
    await s.close()

asyncio.run(main())
