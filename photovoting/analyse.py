"""Optionale Kopplung an die Fotoanalyse (eigenes Produkt).

Ist PV_ANALYSE gesetzt (Datenordner der Fotoanalyse mit fotos.db und vorschau/), nutzt die Diaschau deren
Ergebnisse, zugeordnet über den Dateipfad:
- Gesichter: Ken-Burns zielt auf die Gesichter;
- Bildklassen: Screenshots, Dokumente usw. werden weggelassen; Mosaike bevorzugen Fotos mit Menschen;
- Vorschaubilder: schon vorhandene Vorschauen werden mitbenutzt.
Ohne Fotoanalyse läuft alles auch, nur ohne diese Verfeinerungen. Die Datenbank der Analyse wird nur gelesen.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

WEGLASSEN = {"versehentlich", "notiz_schild", "produkt_preis", "dokument", "screenshot", "karte_meme"}
MOSAIK_GUT = {"menschen", "landschaft_reise", "tiere", "essen"}


class Analyse:
    def __init__(self, ordner: Path | None):
        self.db = ordner / "fotos.db" if ordner else None
        self.vorschau_ordner = ordner / "vorschau" if ordner else None
        self.aktiv = bool(self.db and self.db.exists())
        self.nach_pfad: dict[str, tuple[str, str | None, bool]] = {}   # pfad -> (sha, kategorie, mit Gesicht)

    def _con(self):
        return sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=60)

    def laden(self):
        if not self.aktiv:
            return
        try:
            with self._con() as con:
                mit_gesicht = {r[0] for r in con.execute("SELECT sha FROM gesichter_fertig WHERE anzahl > 0")}
                self.nach_pfad = {pfad: (sha, kat, sha in mit_gesicht) for pfad, sha, kat in con.execute(
                    "SELECT d.pfad, d.sha, k.kategorie FROM dateien d LEFT JOIN klassen k ON k.sha = d.sha "
                    "WHERE d.sha IS NOT NULL")}
        except sqlite3.Error as e:
            print("Analyse nicht lesbar:", e, flush=True)

    def info(self, pfad: str) -> tuple[str | None, str | None, bool]:
        return self.nach_pfad.get(pfad, (None, None, False))

    def weglassen(self, pfad: str) -> bool:
        return self.info(pfad)[1] in WEGLASSEN

    def schoen(self, pfad: str) -> bool:
        _, kat, gesicht = self.info(pfad)
        return kat in MOSAIK_GUT and gesicht

    def vorschau(self, a_sha: str | None) -> Path | None:
        if not (self.aktiv and a_sha):
            return None
        p = self.vorschau_ordner / a_sha[:2] / f"{a_sha}.jpg"
        return p if p.exists() else None

    def gesichter(self, a_shas: list[str]) -> dict[str, list]:
        aus: dict[str, list] = {}
        if not (self.aktiv and a_shas):
            return aus
        try:
            with self._con() as con:
                for k in range(0, len(a_shas), 500):
                    teil = a_shas[k:k + 500]
                    for sha, x, y, b, h in con.execute(
                            f"SELECT sha, x, y, b, h FROM gesichter WHERE sicherheit > 0.8 AND sha IN "
                            f"({','.join('?' * len(teil))})", teil):
                        aus.setdefault(sha, []).append([round(x, 3), round(y, 3), round(b, 3), round(h, 3)])
        except sqlite3.Error:
            pass
        return aus
