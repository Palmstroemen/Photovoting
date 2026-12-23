"""Testet das Quiz „Wann war das?“ gegen eine Test-Instanz (nur mit Kopie der Datenbank!).
Aufruf: python quiz_test.py ws://localhost:8086/ws Ordnerpfad"""
import asyncio, json, sys
import aiohttp

URL, PFAD = sys.argv[1], sys.argv[2]
SPIELER = [("t-alex", "Alex"), ("t-bea", "Bea"), ("t-chris", "Chris")]
PUNKTE = (10, 7, 5, 3, 2, 1)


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
    an = lambda m: ws["t-alex"].send_str(json.dumps(m))
    if zust["t-alex"]["modus"] != "auswahl":
        await an(dict(typ="stopp")); await asyncio.sleep(1)
    await an(dict(typ="waehlen", pfad=PFAD)); await asyncio.sleep(1)
    await an(dict(typ="spielmodus", modus="geschmack"))
    await an(dict(typ="einstellungen", quiz_alle=5)); await asyncio.sleep(0.5)
    await an(dict(typ="start", fortsetzen=False)); await asyncio.sleep(4.5)
    vorher = zust["t-bea"]["item"]["id"], zust["t-bea"]["position"]

    async def quiz_runde(titel):
        q = zust["t-bea"]["quiz"]
        it = zust["t-bea"]["item"]
        print(f"{titel}: Quiz aktiv, Bild {it['id']} datum={it['datum']!r} titel={it['titel']!r} quelle={it['quelle']!r} "
              f"Spanne {q['von']}–{q['bis']}, rest {q['rest']:.0f}s")
        tipps = {"t-alex": q["von"], "t-bea": q["bis"], "t-chris": (q["von"] + q["bis"]) // 2}
        for k, j in tipps.items():
            # Stimme während des Quiz muss ignoriert werden
            await ws[k].send_str(json.dumps(dict(typ="stimme", wert=1)))
            await ws[k].send_str(json.dumps(dict(typ="antwort", jahr=j)))
            await asyncio.sleep(0.3)
        print("  geantwortet:", zust["t-bea"]["quiz"]["geantwortet"], " Stimmen:", [t["gestimmt"] for t in zust["t-bea"]["teilnehmer"]])
        await asyncio.sleep(1.6)
        q = zust["t-bea"]["quiz"]
        print(f"  aufgedeckt={q['aufgedeckt']} Lösung {q['loesung']} ({q['datum']}, {q['ordner']})")
        for e in q["ergebnis"]:
            soll = PUNKTE[abs(e["tipp"] - q["loesung"])] if abs(e["tipp"] - q["loesung"]) < 6 else 0
            print(f"  {e['name']}: Tipp {e['tipp']} +{e['plus']} (erwartet +{soll}) {'OK' if soll == e['plus'] else 'FEHLER'}")
        print("  ich(Bea) quiz_tipp:", zust["t-bea"]["ich"]["quiz_tipp"])
        await asyncio.sleep(6.5)
        z = zust["t-bea"]
        print(f"  danach: quiz={z['quiz']}, Bild {z['item']['id']} Position {z['position']}, Punkte {[(t['name'], t['punkte']) for t in z['teilnehmer']]}")

    # 1) von Hand
    await an(dict(typ="quiz")); await asyncio.sleep(0.6)
    await quiz_runde("Von Hand")
    print("  zurück beim selben Bild:", (zust["t-bea"]["item"]["id"], zust["t-bea"]["position"]) == vorher)
    # 2) automatisch nach 5 Bildern: schnell durchstimmen
    for n in range(8):
        if zust["t-bea"].get("quiz"):
            break
        z = zust["t-bea"]
        print(f"    Position {z['position'][0]} art={z['item']['art']} aufdeckung={bool(z.get('aufdeckung'))}")
        for k in ws:
            await ws[k].send_str(json.dumps(dict(typ="stimme", wert=1 if z['item']['art'] == 'bild' else -1)))
        await asyncio.sleep(1.5 + 3.8)
    if zust["t-bea"].get("quiz"):
        await quiz_runde(f"Automatisch (nach Bild {zust['t-bea']['position'][0]})")
    else:
        print("FEHLER: kein automatisches Quiz")
    # 3) weitere Quizbilder: Plausibilität von Jahr und Ordner
    for n in range(4):
        await an(dict(typ="quiz")); await asyncio.sleep(0.5)
        await an(dict(typ="weiter")); await asyncio.sleep(0.5)   # Master deckt sofort auf
        q = zust["t-bea"]["quiz"]
        print(f"  Stichprobe: {q['loesung']} · {q['datum']} · {q['ordner']}")
        await an(dict(typ="weiter")); await asyncio.sleep(0.5)
    await an(dict(typ="halten")); await asyncio.sleep(0.5)
    await an(dict(typ="beenden")); await asyncio.sleep(1)
    e = zust["t-bea"].get("ende") or {}
    print("Ende:", e.get("rangliste"), e.get("zeitreisender"))
    await s.close()

asyncio.run(main())
