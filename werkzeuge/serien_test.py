"""Testet das Serien-Duell gegen eine Test-Instanz (nur mit Kopie der Datenbank!).
Aufruf: python serien_test.py ws://localhost:8086/ws Ordnerpfad"""
import asyncio, json, sys
import aiohttp

URL, PFAD = sys.argv[1], sys.argv[2]


async def main():
    s = aiohttp.ClientSession()
    ws, zust = {}, {}
    for k, name in [("t-alex", "Alex"), ("t-bea", "Bea")]:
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
    an = lambda m: ws["t-alex"].send_str(json.dumps(m))
    if zust["t-alex"]["modus"] != "auswahl":
        await an(dict(typ="stopp")); await asyncio.sleep(1)
    await an(dict(typ="waehlen", pfad=PFAD)); await asyncio.sleep(1.5)
    await an(dict(typ="spielmodus", modus="gemuetlich"))
    await an(dict(typ="einstellungen", serie_ohne_herz="fragen", quiz_alle=0))
    await an(dict(typ="start", fortsetzen=False)); await asyncio.sleep(4.5)
    for n in range(40):
        if zust["t-bea"]["item"]["art"] == "serie":
            break
        await an(dict(typ="weiter")); await asyncio.sleep(0.3)
    it = zust["t-bea"]["item"]
    print("Position", zust["t-bea"]["position"], "art", it["art"], "Bilder", len(it.get("mitglieder", [])),
          [m["datum"] for m in it.get("mitglieder", [])][:2], it["quelle"])
    m = [x["sha"] for x in it["mitglieder"]]
    for k in ws:
        await ws[k].send_str(json.dumps(dict(typ="serie_stimme", sha=m[0], wert=2)))
        await ws[k].send_str(json.dumps(dict(typ="serie_stimme", sha=m[1], wert=-1)))
        await ws[k].send_str(json.dumps(dict(typ="stimme", wert=1)))   # normale Stimme muss ignoriert werden
    await asyncio.sleep(0.5)
    sr = zust["t-bea"]["serie"]
    print("Phase", sr["phase"], "Zählung live:", sr.get("zaehlung"), "meine:", zust["t-bea"]["ich"]["serie"])
    for k in ws:
        await ws[k].send_str(json.dumps(dict(typ="serie_fertig", fertig=True)))
    await asyncio.sleep(0.6)
    sr = zust["t-bea"]["serie"]
    e = sr.get("ergebnis") or {}
    print("Phase", sr["phase"], "Krone ok:", e.get("krone") == m[0], "weg ok:", e.get("weg") == [m[1]],
          "ohne Herz:", len(e.get("ohne_herz", [])), "offen:", e.get("offen"))
    await asyncio.sleep(1)
    print("noch offen (wartet auf Spielleiter):", zust["t-bea"]["serie"]["ergebnis"]["offen"], "Position", zust["t-bea"]["position"])
    await an(dict(typ="serie_entscheidung", wahl="behalten")); await asyncio.sleep(0.5)
    print("Entscheidung:", zust["t-bea"]["serie"]["ergebnis"]["entscheidung"])
    await asyncio.sleep(3.5)
    print("danach Position", zust["t-bea"]["position"], "art", zust["t-bea"]["item"]["art"])
    await an(dict(typ="halten")); await asyncio.sleep(0.4)
    await an(dict(typ="beenden")); await asyncio.sleep(1)
    print("Fotograf:", zust["t-bea"]["ende"].get("fotograf"))
    print("LOESCHWUNSCH_SHA", m[1])
    await s.close()

asyncio.run(main())
