"""Kontakt nach außen – nur diese beiden Dinge, beide abschaltbar:

1. Update-Hinweis: Einmal am Tag wird `latest.json` von der Projektseite geholt (reiner Abruf, es wird nichts über
   die Familie mitgeschickt). Erst nach Zustimmung des Spielleiters („Nach neuen Versionen suchen?“).
   Format: {"version": "0.2.0", "datum": "2027-01-10", "neu": {"de": [...], "en": [...]},
            "tickets": {"42": "0.2.0", "51": "0.1.3"}, "seite": "https://…/releases/tag/v0.2.0"}
   `tickets` sammelt alle erledigten Ticketnummern mit der Version, in der sie umgesetzt wurden.
2. Feedback: Wünsche, Fehler und Lob landen zuerst im Postausgang (Tabelle `feedback`) und werden an den
   Empfangsdienst (PV_FEEDBACK_URL) geschickt, der daraus ein Ticket macht und die Nummer zurückgibt. Ohne
   Internet oder ohne Empfangsdienst bleibt die Meldung liegen und wird später gesendet.
"""
from __future__ import annotations

import asyncio
import json
import platform
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import aiohttp

from . import __version__

UPDATE_URL = "https://palmstroemen.github.io/Photovoting/latest.json"
FEEDBACK_URL = "https://photovoting-feedback.photovoting.workers.dev/feedback"     # Empfangsdienst (feedback-dienst/), je Installation über PV_FEEDBACK_URL änderbar
ARTEN = ("fehler", "wunsch", "lob")
TEXT_MAX = 4000


def version_tupel(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3]) or (0,)


def neuer(a: str, b: str) -> bool:
    """Ist Version a neuer als b?"""
    return version_tupel(a) > version_tupel(b)


class Aussen:
    def __init__(self, daten: Path, update_url: str, feedback_url: str):
        self.db = daten / "photovoting.db"
        self.update_url, self.feedback_url = update_url, feedback_url
        self.update: dict | None = None        # zuletzt geholte latest.json
        self.update_zeit = 0.0
        self.pruefen = None                    # None = noch nicht gefragt, True/False = Antwort des Spielleiters
        self.geaendert = asyncio.Event()       # weckt die Schleife (neue Meldung, Prüfen eingeschaltet)
        self.bei_aenderung = None              # Rückruf: Zustand an alle schicken
        self._cache: dict[str, list] = {}       # person -> meldungen(), wird bei jeder Änderung geleert
        with self._con() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, zeit TEXT, person TEXT, art TEXT,
                           text TEXT, mail TEXT, technik TEXT, ticket INTEGER, gesendet TEXT, fehler TEXT)""")

    def _con(self):
        return sqlite3.connect(self.db, timeout=30)

    # ---------------------------------------------------------------- Update
    @property
    def version(self) -> str:
        return __version__

    def update_zustand(self) -> dict | None:
        """Für das Spielleiter-Handy: neue Version (falls es eine gibt)."""
        u = self.update
        if not u or not neuer(u.get("version", ""), __version__):
            return None
        return dict(version=u["version"], datum=u.get("datum", ""), neu=u.get("neu", {}), seite=u.get("seite", ""))

    async def _update_holen(self, sitzung: aiohttp.ClientSession):
        try:
            async with sitzung.get(self.update_url, timeout=aiohttp.ClientTimeout(total=20),
                                   headers={"User-Agent": f"Photovoting/{__version__}"}) as r:
                if r.status == 200:
                    u = json.loads(await r.text())
                    if isinstance(u, dict) and isinstance(u.get("version"), str):
                        self.update = u
                        print(f"Update-Prüfung: neueste Version {u['version']}, installiert {__version__}", flush=True)
        except Exception as e:      # kein Internet o. ä.: morgen wieder
            print("Update-Prüfung fehlgeschlagen:", type(e).__name__, flush=True)
        self.update_zeit = time.time()

    # ---------------------------------------------------------------- Feedback
    def melden(self, person: str, art: str, text: str, mail: str, technik: dict | None) -> int | None:
        text = (text or "").strip()[:TEXT_MAX]
        mail = (mail or "").strip()[:200]
        if art not in ARTEN or len(text) < 3 or (mail and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail)):
            return None
        with self._con() as con:
            cur = con.execute("INSERT INTO feedback (zeit, person, art, text, mail, technik) VALUES (?,?,?,?,?,?)",
                              (datetime.now().isoformat(timespec="seconds"), person, art, text, mail,
                               json.dumps(technik, ensure_ascii=False) if technik else None))
            neu = cur.lastrowid
        self._cache.clear()
        self.geaendert.set()
        return neu

    def meldungen(self, person: str) -> list[dict]:
        """Die letzten Meldungen dieser Person, mit Ticketnummer bzw. Stand – und ob sie im Update erledigt sind."""
        if person in self._cache:
            return self._cache[person]
        tickets = self.update.get("tickets", {}) if self.update else {}
        if not isinstance(tickets, dict):
            tickets = {}
        with self._con() as con:
            zeilen = con.execute("SELECT id, art, text, ticket, gesendet FROM feedback WHERE person=? ORDER BY id DESC LIMIT 5",
                                 (person,)).fetchall()
        def erledigt(tk):
            v = tickets.get(str(tk)) if tk else None
            return v if isinstance(v, str) else None
        self._cache[person] = [dict(id=i, art=a, text=t[:60], ticket=tk, gesendet=bool(g), erledigt=erledigt(tk),
                                    installiert=bool(erledigt(tk)) and not neuer(erledigt(tk), __version__))
                               for i, a, t, tk, g in zeilen]
        return self._cache[person]

    async def _senden(self, sitzung: aiohttp.ClientSession) -> bool:
        if not self.feedback_url:
            return False
        with self._con() as con:
            offen = con.execute("SELECT id, art, text, mail, technik FROM feedback WHERE ticket IS NULL ORDER BY id LIMIT 5").fetchall()
        neu = False
        for id_, art, text, mail, technik in offen:
            daten = dict(art=art, text=text, mail=mail or "", technik=json.loads(technik) if technik else None,
                         version=__version__)
            try:
                async with sitzung.post(self.feedback_url, json=daten, timeout=aiohttp.ClientTimeout(total=30),
                                        headers={"User-Agent": f"Photovoting/{__version__}"}) as r:
                    antwort = await r.json(content_type=None) if r.status in (200, 201) else None
                    nummer = int(antwort["nummer"]) if antwort and str(antwort.get("nummer", "")).isdigit() else None
                    fehler = None if nummer else f"HTTP {r.status}"
            except Exception as e:
                nummer, fehler = None, type(e).__name__
            with self._con() as con:
                if nummer:
                    con.execute("UPDATE feedback SET ticket=?, gesendet=?, fehler=NULL WHERE id=?",
                                (nummer, datetime.now().isoformat(timespec="seconds"), id_))
                    neu = True
                else:
                    con.execute("UPDATE feedback SET fehler=? WHERE id=?", (fehler, id_))
            if not nummer:
                break               # später wieder versuchen
        return neu

    # ---------------------------------------------------------------- Schleife
    async def laufen(self):
        warte = 60
        async with aiohttp.ClientSession() as sitzung:
            while True:
                try:
                    self.geaendert.clear()
                    neu = False
                    if self.pruefen and time.time() - self.update_zeit > 24 * 3600:
                        await self._update_holen(sitzung)
                        neu = True
                    if await self._senden(sitzung):
                        neu = True
                    if neu:
                        self._cache.clear()
                    if neu and self.bei_aenderung:
                        await self.bei_aenderung()
                except Exception as e:
                    print("Kontakt nach außen:", type(e).__name__, e, flush=True)
                try:
                    await asyncio.wait_for(self.geaendert.wait(), timeout=warte)
                except asyncio.TimeoutError:
                    pass


def technik(bestand_dateien: int, browser: str) -> dict:
    """Technische Angaben zu einer Fehlermeldung – nie Fotos, Namen oder Pfade."""
    return dict(version=__version__, system=f"{platform.system()} {platform.machine()}",
                python=platform.python_version(), dateien=bestand_dateien, browser=(browser or "")[:200])
