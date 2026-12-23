"""Testet „Bester Fotograf“ gegen eine Test-Instanz (nur mit Kopie der Datenbank!): zwei Spieler schauen im
gemütlichen Modus ein paar Bilder, vergeben Herzen je nach Quelle; am Ende wird der Titel mit der eigenen Rechnung
verglichen.  Aufruf: python fotograf_test.py ws://localhost:8086/ws Ordnerpfad Anzahl"""
import asyncio, json, sys
import aiohttp

URL, PFAD, ANZAHL = sys.argv[1], sys.argv[2], int(sys.argv[3])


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
    await an(dict(typ="waehlen", pfad=PFAD)); await asyncio.sleep(1)
    await an(dict(typ="spielmodus", modus="gemuetlich"))
    await an(dict(typ="start", fortsetzen=False)); await asyncio.sleep(4.5)
    gesehen, herzen = {}, {}
    quellen_reihe = []
    for n in range(ANZAHL):
        it = zust["t-bea"]["item"]
        q = it["quelle"]
        if q and q not in quellen_reihe:
            quellen_reihe.append(q)
        gesehen.setdefault(it["sha"], q)
        # Alex mag die zweite Quelle (Liebling), Bea findet alles schön
        wa = 2 if len(quellen_reihe) > 1 and q == quellen_reihe[1] else -1
        await ws["t-alex"].send_str(json.dumps(dict(typ="stimme", wert=wa)))
        await ws["t-bea"].send_str(json.dumps(dict(typ="stimme", wert=1)))
        herzen[it["sha"]] = (3 if wa == 2 else 0) + 1
        await an(dict(typ="weiter")); await asyncio.sleep(0.4)
    await an(dict(typ="halten")); await asyncio.sleep(0.4)
    await an(dict(typ="beenden")); await asyncio.sleep(1)
    bilder, hz = {}, {}
    for sha, q in gesehen.items():
        if q:
            bilder[q] = bilder.get(q, 0) + 1
            hz[q] = hz.get(q, 0) + herzen.get(sha, 0)
    print("Quellen:", {q: (bilder[q], hz[q], round(hz[q] / bilder[q], 2)) for q in bilder})
    print("Server:", zust["t-bea"]["ende"].get("fotograf"))
    await s.close()

asyncio.run(main())
