"""Testet den Spielmodus „Familiengeschmack“ gegen eine Test-Instanz: drei simulierte Handys stimmen ab.
Aufruf: python spiel_test.py ws://localhost:8086/ws [Ordnerpfad]   – nur gegen eine Test-Instanz mit DB-Kopie!"""
import asyncio, json, sys
import aiohttp

URL = sys.argv[1]
SPIELER = [("t-alex", "Alex"), ("t-bea", "Bea"), ("t-chris", "Chris")]
# Stimmen je Bild: Alex, Bea, Chris  (2 = Liebling, 1 = schön, -1 = naja)
PLAN = [(1, 1, 1), (2, 1, 2), (-1, 1, 2), (1, 1, -1)]


async def main():
    s = aiohttp.ClientSession()
    ws = {}
    zust = {}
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
    leiter = ws["t-alex"]
    z = zust["t-alex"]
    pfad = sys.argv[2] if len(sys.argv) > 2 else None
    if z["modus"] != "auswahl":
        await leiter.send_str(json.dumps(dict(typ="stopp"))); await asyncio.sleep(1)
    if not pfad:
        o = zust["t-alex"]["ordner"]
        pfad = o["unterordner"][0]["pfad"]
    await leiter.send_str(json.dumps(dict(typ="waehlen", pfad=pfad))); await asyncio.sleep(1)
    await leiter.send_str(json.dumps(dict(typ="spielmodus", modus="geschmack"))); await asyncio.sleep(0.5)
    print("Lobby:", zust["t-bea"]["modus"], zust["t-bea"]["spielmodus"], zust["t-bea"]["gewaehlt"]["name"])
    await leiter.send_str(json.dumps(dict(typ="start", fortsetzen=False)))
    await asyncio.sleep(4.5)
    for stimmen in PLAN:
        z = zust["t-alex"]; pos = z["position"][0]
        for (k, _), w in zip(SPIELER, stimmen):
            await ws[k].send_str(json.dumps(dict(typ="stimme", wert=w)))
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.3)
        print(f"Bild {pos}: verdeckt? aufdeckung={zust['t-bea'].get('aufdeckung')}")
        await asyncio.sleep(1.5)
        z = zust["t-bea"]
        print(f"  aufgedeckt: {[(a['name'], a['wert'], a['plus'], a['schnell']) for a in (z.get('aufdeckung') or [])]}")
        print(f"  Punkte: {[(t['name'], t['punkte']) for t in z['teilnehmer']]}  ich(Bea)+{z['ich']['plus']}")
        # Nachträgliche Änderung muss ignoriert werden
        await ws["t-chris"].send_str(json.dumps(dict(typ="stimme", wert=-1)))
        await asyncio.sleep(3.5)
        print(f"  danach Position {zust['t-bea']['position'][0]}")
    await leiter.send_str(json.dumps(dict(typ="halten"))); await asyncio.sleep(0.5)
    await leiter.send_str(json.dumps(dict(typ="beenden"))); await asyncio.sleep(1)
    e = zust["t-bea"].get("ende") or {}
    print("Ende:", e.get("rangliste"), e.get("wellenlaenge"))
    await s.close()

asyncio.run(main())
