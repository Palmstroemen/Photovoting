"""Testet „Kein Duell“ (Serie einzeln zeigen) gegen eine Test-Instanz (nur mit Kopie der Datenbank!)."""
import asyncio, json, sys
import aiohttp

URL, PFAD = sys.argv[1], sys.argv[2]


async def main():
    s = aiohttp.ClientSession()
    w = await s.ws_connect(URL)
    zust = {}
    await w.send_str(json.dumps(dict(typ="hallo", rolle="handy", kennung="t-alex", seite="test")))
    await w.send_str(json.dumps(dict(typ="name", name="Alex", kennung="t-alex")))

    async def lesen():
        async for m in w:
            d = json.loads(m.data)
            if d.get("typ") == "zustand":
                zust["z"] = d
    asyncio.create_task(lesen())
    await asyncio.sleep(1)
    an = lambda m: w.send_str(json.dumps(m))
    if zust["z"]["modus"] != "auswahl":
        await an(dict(typ="stopp")); await asyncio.sleep(1)
    await an(dict(typ="waehlen", pfad=PFAD)); await asyncio.sleep(1.5)
    await an(dict(typ="start", fortsetzen=False)); await asyncio.sleep(4.5)
    gemischt = 0
    for n in range(int(sys.argv[3]) if len(sys.argv) > 3 else 60):
        it = zust["z"]["item"]
        if it["art"] == "serie":
            q = {m["quelle"] for m in it["mitglieder"]}
            if len(q) > 1:
                gemischt += 1
                if gemischt == 1:
                    print("Serie aus mehreren Geräten:", q, "an Position", zust["z"]["position"])
                    vor = zust["z"]["position"]
                    nm = len(it["mitglieder"])
                    await an(dict(typ="serie_einzeln")); await asyncio.sleep(0.6)
                    z = zust["z"]
                    print("nach Kein Duell:", z["item"]["art"], z["position"], "erwartet Gesamt", vor[1] + nm - 1,
                          "OK" if z["position"] == [vor[0], vor[1] + nm - 1] and z["item"]["art"] == "bild" else "FEHLER")
                    for k in range(nm):
                        await an(dict(typ="weiter")); await asyncio.sleep(0.3)
                    print("nach", nm, "× weiter:", zust["z"]["position"], zust["z"]["item"]["art"])
                    continue
            await an(dict(typ="weiter")); await asyncio.sleep(0.3)   # auswerten
        await an(dict(typ="weiter")); await asyncio.sleep(0.3)
    print("gemischte Serien in den ersten Einträgen:", gemischt)
    await s.close()

asyncio.run(main())
