"""Einmaliger Umzug: Bewertungen, Drehungen, Helligkeit, Aussortiertes, Fortsetzen-Stellen und Einstellungen aus der
alten Diaschau (Teil der Fotoanalyse, Datei diaschau.db, Schlüssel = Prüfsumme der Analyse) in photovoting.db
übernehmen, umgeschlüsselt auf die eigene Inhaltskennung.

Zuordnung: alte Prüfsumme -> Pfad (aus fotos.db der Analyse) -> Inhaltskennung (aus dem Katalog; ist die Datei dort
noch nicht gelesen, wird die Kennung direkt aus der Datei berechnet). Bestehende Einträge in photovoting.db werden
nicht überschrieben. Die alte Datei bleibt unverändert.
"""
from __future__ import annotations

import os
import sqlite3
from collections import Counter
from pathlib import Path

from .katalog import kennung_und_kopf
from .server import Bewertungen

TABELLEN = {   # Tabelle -> Spalten (sha zuerst)
    "bewertungen": ["sha", "person", "wert", "zeit", "pfad"],
    "aussortiert": ["sha", "person", "zeit", "pfad"],
    "drehung": ["sha", "grad", "person", "zeit", "pfad"],
    "helligkeit": ["sha", "gamma", "person", "zeit", "pfad"],
}


def umziehen(daten: Path, alt: Path, analyse: Path):
    quellen = Path(os.environ.get("PV_QUELLEN", "/quellen"))
    Bewertungen(daten)                                  # legt die Tabellen an
    neu = sqlite3.connect(daten / "photovoting.db", timeout=60)
    altdb = sqlite3.connect(f"file:{alt}?mode=ro", uri=True)
    fotos = sqlite3.connect(f"file:{analyse / 'fotos.db'}?mode=ro", uri=True)
    katalog = dict(neu.execute("SELECT pfad, kennung FROM dateien WHERE kennung IS NOT NULL"))
    cache: dict[str, str | None] = {}
    z = Counter()

    def kennung(a_sha: str) -> str | None:
        if a_sha in cache:
            return cache[a_sha]
        k = None
        for (pfad,) in fotos.execute("SELECT pfad FROM dateien WHERE sha = ?", (a_sha,)):
            k = katalog.get(pfad)
            if not k:
                voll = quellen / pfad
                try:
                    k = kennung_und_kopf(voll, voll.stat().st_size)[0]
                except OSError:
                    continue
            break
        cache[a_sha] = k
        return k

    def tabelle_da(name):
        return altdb.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone()

    for t, spalten in TABELLEN.items():
        if not tabelle_da(t):
            continue
        for zeile in altdb.execute(f"SELECT {', '.join(spalten)} FROM {t}"):
            k = kennung(zeile[0])
            if not k:
                z[f"{t}: nicht gefunden"] += 1
                continue
            neu.execute(f"INSERT OR IGNORE INTO {t} ({', '.join(spalten)}) VALUES ({', '.join('?' * len(spalten))})",
                        (k, *zeile[1:]))
            z[f"{t}: übernommen"] += 1
    if tabelle_da("fortsetzen"):
        for ordner, a_sha, pos, anzahl, zeit in altdb.execute("SELECT ordner, sha, position, anzahl, zeit FROM fortsetzen"):
            k = kennung(a_sha)
            if k:
                neu.execute("INSERT OR IGNORE INTO fortsetzen VALUES (?,?,?,?,?)", (ordner, k, pos, anzahl, zeit))
                z["fortsetzen: übernommen"] += 1
            else:
                z["fortsetzen: nicht gefunden"] += 1
    if tabelle_da("einstellungen"):
        for schluessel, wert in altdb.execute("SELECT schluessel, wert FROM einstellungen"):
            neu.execute("INSERT OR IGNORE INTO einstellungen VALUES (?,?)", (schluessel, wert))
            z["einstellungen: übernommen"] += 1
    neu.commit()
    for k, v in sorted(z.items()):
        print(f"  {k}: {v}")
