"""Testet Update-Hinweis und Feedback gegen eine Test-Instanz (DB-Kopie), mit nachgestellter latest.json
(PV_UPDATE_URL) und nachgestelltem Empfangsdienst (PV_FEEDBACK_URL).
Aufruf: python aussen_test.py ws://localhost:8086/ws /pfad/zur/latest.json"""
import asyncio, json, sys
import aiohttp

URL, LATEST = sys.argv[1], sys.argv[2]


def latest(version, tickets):
    json.dump(dict(version=version, datum="2027-01-10", neu=dict(de=["Neu A", "Neu B"], en=["New A", "New B"]),
                   tickets=tickets, seite="https://example.org/v"), open(LATEST, "w"))


async def main():
    s = aiohttp.ClientSession()
    ws, zust, antworten = {}, {}, []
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
            elif d.get("typ") == "feedback_antwort":
                antworten.append((k, d["ok"]))
    for k in ws:
        asyncio.create_task(lesen(k))
    await asyncio.sleep(1)
    A, B = ws["t-alex"], ws["t-bea"]
    sende = lambda w, **m: w.send_str(json.dumps(m))
    ia, ib = zust["t-alex"]["ich"], zust["t-bea"]["ich"]
    print("Programm:", zust["t-alex"]["programm"], "| Frage an Leiter:", ia.get("update_frage"), "| Bea bekommt Frage:", ib.get("update_frage"))
    await sende(B, typ="update_pruefen", an=True); await asyncio.sleep(1)
    print("Bea (kein Leiter) darf nicht einschalten:", zust["t-alex"]["ich"].get("update_pruefen") is False)
    latest("0.2.0", {"42": "0.2.0"})
    await sende(A, typ="update_pruefen", an=True); await asyncio.sleep(3)
    ia = zust["t-alex"]["ich"]
    print("Leiter sieht Update:", ia.get("update") and ia["update"]["version"], "| Frage noch offen:", ia.get("update_frage"),
          "| Bea sieht Update:", zust["t-bea"]["ich"].get("update"))
    # Feedback von Bea, ein ungültiges und ein gültiges
    await sende(B, typ="feedback", art="wunsch", text="x", mail=""); await asyncio.sleep(0.5)
    await sende(B, typ="feedback", art="fehler", text="Das Quiz hängt bei Videos", mail="bea@example.org",
                technik=True, browser="TestBrowser/1.0"); await asyncio.sleep(3)
    print("Antworten:", antworten)
    print("Beas Meldungen:", zust["t-bea"]["ich"]["meldungen"])
    print("Alex Meldungen:", zust["t-alex"]["ich"]["meldungen"])
    # Nach dem „Update“: installierte Version enthält Ticket 42
    latest("0.1.0", {"42": "0.1.0"})
    await sende(A, typ="update_pruefen", an=False); await asyncio.sleep(0.5)
    await sende(A, typ="update_pruefen", an=True); await asyncio.sleep(3)
    print("Nach Update – Leiter-Hinweis:", zust["t-alex"]["ich"].get("update"), "| Bea:", zust["t-bea"]["ich"]["meldungen"])
    await s.close()

asyncio.run(main())
