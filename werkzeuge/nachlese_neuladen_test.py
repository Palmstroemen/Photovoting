"""Aussortiertes Bild bleibt nach dem Neuladen des Katalogs in der Nachlese sichtbar und zurückholbar.
Aufruf: python nachlese_neuladen_test.py http://localhost:8086 Ordnerpfad shaA shaB"""
import asyncio, json, sys
import aiohttp

BASIS, PFAD, A, B = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], sys.argv[4]


async def main():
    async with aiohttp.ClientSession() as s:
        async def aktion(**m):
            async with s.post(BASIS + "/nachlese/aktion", json=m) as r:
                return (await r.json())["ok"]
        async def daten():
            async with s.get(BASIS + "/nachlese/daten") as r:
                return {b["sha"]: b for b in (await r.json())["bilder"]}
        print("A und B löschen:", await aktion(sha=A, aktion="loeschen"), await aktion(sha=B, aktion="loeschen"))
        print("B zurückholen (erzwingt Neuladen):", await aktion(sha=B, aktion="zurueckholen"))
        ws = await s.ws_connect(BASIS.replace("http", "ws") + "/ws")
        await ws.send_str(json.dumps(dict(typ="hallo", rolle="handy", kennung="t-neu", seite="test")))
        await ws.send_str(json.dumps(dict(typ="name", name="Neu", kennung="t-neu")))
        await asyncio.sleep(0.5)
        await ws.send_str(json.dumps(dict(typ="stopp"))); await asyncio.sleep(0.5)
        await ws.send_str(json.dumps(dict(typ="waehlen", pfad=PFAD))); await asyncio.sleep(4)
        await ws.close()
        a = (await daten())[A]
        print("A nach Neuladen: id", a["id"], "| noch am Ort", a["aussortiert"]["vorhanden"], "| gross", a["gross"], "| klein", a["klein"])
        async with s.get(BASIS + a["gross"]) as r:
            print("Großes Bild:", r.status, r.content_type)
        async with s.get(BASIS + a["klein"]) as r:
            print("Kleines Bild:", r.status, r.content_type)
        print("A zurückholen:", await aktion(sha=A, aktion="zurueckholen"))
        print("A wieder frei:", (await daten())[A]["aussortiert"] is None)

asyncio.run(main())
