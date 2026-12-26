"""Familien-Diaschau: Der Fernseher zeigt Ordner aus dem Archiv, alle bewerten mit dem Handy.

Ein kleiner Webserver (aiohttp) auf dem Server im Heimnetz:
  /tv          Seite für den Fernseher (Vollbild, Überblendung, Ken-Burns, Zwischenkarten, Namensleiste)
  /            Seite fürs Handy (Name, Ordnerwahl, Wischen zum Bewerten, Tippen und Halten zum Anhalten)
  /ws          Live-Verbindung; der Server hält den Zustand und verteilt ihn an alle Bildschirme
  /bild/<id>   Original von der Synology (nur lesend), auf Fernsehgröße gebracht, zwischengespeichert
  /video/<id>  Video als H.264/MP4 (entflochten, volle Länge), zwischengespeichert

Die Reihenfolge: alle Ordner unter dem gewählten Ordner, je Ordner ein Block, die Blöcke nach ihrem frühesten
Foto sortiert, innerhalb nach Aufnahmezeit. Unterordner „~ Rest“ werden übersprungen. Das erste Bild eines
Blocks trägt den Ordnernamen als Einblendung.

Daten: alles in daten/photovoting.db (Katalog, Bewertungen, Einstellungen …). Bewertungen hängen an der
Inhaltskennung aus dem Katalog (Spalte „sha“), damit sie Umbenennen und Verschieben überstehen. Werte: 2 = Lieblingsbild, 1 = schön, -1 = muss nicht sein.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import sqlite3
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from aiohttp import WSMsgType, web
from PIL import Image, ImageOps

from . import __version__
from .analyse import Analyse
from .katalog import Katalog

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

HIER = Path(__file__).parent / "web"
VERSION = str(int(time.time()))   # neu bei jedem Start: offene Seiten laden sich dann selbst neu
REST = "~ Rest"
BILD_MAX = (2304, 1440)        # etwas größer als Full HD, damit der Ken-Burns-Zoom scharf bleibt
VIDEO_UNBEKANNT = 600          # Sicherheitsfrist, wenn die Länge eines Videos nicht bekannt ist
VIDEO_MIN = 3.5                # kürzere Clips (Live-Fotos) überspringen
CACHE_MAX = 6 * 1024**3        # Zwischenspeicher für Fernsehbilder und Videos
TITEL_EXTRA = 3                # Sekunden länger auf dem ersten Bild eines Ordners
NACH_ALLEN = 1.2               # so lange nach der letzten Stimme bis zum nächsten Bild
AUFDECKEN = 3.5                # Spielmodus: so lange stehen die aufgedeckten Stimmen, dann weiter
SPIELMODI = ("gemuetlich", "geschmack")
QUIZ_ZEIT = 25                 # Sekunden zum Raten
QUIZ_ERGEBNIS = 6              # so lange steht die Auflösung
QUIZ_ALLE = (0, 5, 10, 20)
SERIE_SEK = 10                 # Serien-Duell: Fotos (auch verschiedener Geräte), höchstens so viele Sekunden auseinander
SERIE_MAX = 6                  # höchstens so viele Bilder je Serie nebeneinander (längere werden geteilt)
SERIE_ERGEBNIS = 7             # so lange steht das Ergebnis einer Serie
SERIE_OHNE_HERZ = ("fragen", "behalten", "vorschlagen")   # Serienbilder ohne Herz: entscheiden erst in der Nachlese
FOTOGRAF_MIN = 5
SPRACHEN = ("de", "en")        # Sprachdateien in web/i18n/<sprache>.json
ZOOM_MAX = 60                  # so lange hält ein Zoom am Handy das Bild höchstens an               # „Bester Fotograf“: eine Quelle zählt erst ab so vielen gezeigten Bildern     # automatisches Quiz alle N Bilder (0 = aus)
QUIZ_PUNKTE = (10, 7, 5, 3, 2, 1)   # „Wann war das?“: Punkte nach Abstand in Jahren (0, 1, 2 … Jahre daneben)   # gemütlich: wie bisher; geschmack: verdeckt, Punkte für Übereinstimmung
MONATE = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]


def _datum_text(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    return f"{d.day}. {MONATE[d.month - 1]} {d.year}"


_PERSON = re.compile(r"\d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d (.+?)(?:_\d+)?\.\w+$")


def _quelle(name: str, kamera: str | None) -> str:
    """Wer oder was das Bild gemacht hat: Person aus dem Dateinamen (2025-07-17 08.40.04 Mia.jpg -> „Mia“),
    sonst das Kameramodell, etwas aufgeräumt (SONY DSC-HX20V -> „Sony DSC-HX20V“)."""
    m = _PERSON.match(name)
    if m:
        return m.group(1).strip()
    if not kamera:
        return ""
    teile = kamera.replace("CORPORATION", "").replace("Corporation", "").replace("EASTMAN KODAK COMPANY", "Kodak").split()
    if not teile:
        return ""
    if teile[0].isupper() and len(teile[0]) > 2:
        teile[0] = teile[0].capitalize()
    if len(teile) > 1 and teile[1].lower() == teile[0].lower():
        teile.pop(1)
    if teile[0] == "Apple" and len(teile) > 1:
        teile.pop(0)
    return " ".join(teile)


def _gesicht_drehen(g: list, grad: int) -> list:
    """Gesichtsrahmen (x, y, b, h, relativ) mitdrehen, im Uhrzeigersinn um grad."""
    x, y, b, h = g
    if grad == 90:
        return [round(1 - y - h, 3), x, h, b]
    if grad == 180:
        return [round(1 - x - b, 3), round(1 - y - h, 3), b, h]
    if grad == 270:
        return [y, round(1 - x - b, 3), h, b]
    return g


def quiz_jahr(d: dict) -> int | None:
    """Jahr für „Wann war das?“, nur wenn verlässlich: Aufnahmejahr, aber nicht, wenn der Ordnerpfad ein anderes
    Jahr nennt (eingescannte Abzüge tragen oft das Scan-Datum) oder eine Spanne wie „1968 – 2017“."""
    jahr = int(d["aufnahme"][:4]) if d.get("aufnahme") and d["aufnahme"][:4].isdigit() else None
    im_pfad = {int(j) for j in re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", d["ordner"])}
    if len(im_pfad) > 1:
        return None
    if im_pfad:
        return jahr if jahr in im_pfad else None
    return jahr if jahr and 1900 < jahr <= datetime.now().year else None


# ---------------------------------------------------------------- Bestand: was gibt es im Archiv
class Bestand:
    def __init__(self, daten: Path, quellen: Path, wurzeln: list[str], katalog: Katalog, analyse: Analyse):
        self.db, self.quellen, self.wurzeln = daten / "photovoting.db", quellen, wurzeln
        self.katalog, self.analyse = katalog, analyse
        self.mini = daten / "cache" / "mini"
        self.geladen = 0.0
        self.kennung_id: dict[str, int] = {}
        self.dateien: dict[int, dict] = {}
        self.ordner: dict[str, list[int]] = {}       # Ordner -> Dateien direkt darin
        self.zaehler: dict[str, int] = {}            # Ordner -> Dateien darunter (ohne ~ Rest)
        self.titelbild: dict[str, list] = {}         # Ordner -> bis zu 4 Vorschaubilder (sha), über den Ordner verteilt
        self.weg: set[str] = set()                   # aussortierte Inhalte: zählen nicht, Ordner ohne Rest verschwinden
        self.weg_dateien: dict[int, dict] = {}       # aussortiert, aber noch am Ort: nur für die Nachlese (ansehen, zurückholen)
        self.weg_kennung: dict[str, int] = {}
        self.sha_ordner: dict[str, list[str]] = {}   # Inhalt -> Ordner, in denen er liegt
        self.quizbilder: list[int] = []              # Fotos mit verlässlichem Jahr für „Wann war das?“

    def _con(self):
        return sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=60)

    def laden(self, erzwingen=False):
        """Aus dem Katalog laden; neu, sobald der Katalog etwas Neues gelesen hat (höchstens alle 30 s)."""
        if not erzwingen and (self.katalog.geaendert <= self.geladen or time.time() - self.geladen < 30):
            return
        self.geladen = time.time()
        self.analyse.laden()
        dateien, ordner, sha_ordner, kennung_id = {}, {}, {}, {}
        weg_dateien, weg_kennung = {}, {}
        bed = " OR ".join("pfad LIKE ?" for _ in self.wurzeln)
        with self._con() as con:
            for id_, pfad, sha, art, aufnahme, dauer, br, ho, mini, kamera in con.execute(
                    f"SELECT id, pfad, kennung, art, aufnahme, dauer, breite, hoehe, miniatur, kamera FROM dateien "
                    f"WHERE fehler IS NULL AND kennung IS NOT NULL AND ({bed})",
                    [w + "/%" for w in self.wurzeln]):
                if art == "video" and (dauer or 0) < VIDEO_MIN or self.analyse.weglassen(pfad):
                    continue
                a_sha = self.analyse.info(pfad)[0]
                # Vorschau gibt es für jedes Foto: fehlt die eingebettete Miniatur, entsteht sie beim ersten Abruf
                # aus dem Original (/vorschau). „schnell“ = schon vorhanden, für Mosaike bevorzugt.
                schnell = bool(mini) or (art == "bild" and self.analyse.vorschau(a_sha) is not None)
                vs = art == "bild" or schnell
                eltern, name = pfad.rsplit("/", 1)
                if name.startswith("."):
                    continue
                sha_ordner.setdefault(sha, []).append(eltern)
                eintrag = dict(id=id_, pfad=pfad, sha=sha, art=art, aufnahme=aufnahme, dauer=dauer,
                               breite=br, hoehe=ho, vorschau=vs, schnell=schnell, ordner=eltern, quelle=_quelle(name, kamera),
                               a_sha=a_sha, schoen=self.analyse.schoen(pfad) if self.analyse.aktiv else True)
                if sha in self.weg:
                    if sha not in weg_kennung:
                        weg_kennung[sha], weg_dateien[id_] = id_, eintrag
                    continue
                kennung_id.setdefault(sha, id_)
                dateien[id_] = eintrag
                ordner.setdefault(eltern, []).append(id_)
        for ids in ordner.values():
            ids.sort(key=lambda i: (dateien[i]["aufnahme"] or "9999", dateien[i]["pfad"]))
        zaehler, kandidaten = {}, {}
        for o, ids in sorted(ordner.items()):
            if o.endswith("/" + REST) or f"/{REST}/" in o:
                continue
            bilder = [dateien[i]["sha"] for i in ids if dateien[i]["art"] == "bild" and dateien[i]["vorschau"]]
            schoene = [dateien[i]["sha"] for i in ids if dateien[i]["art"] == "bild" and dateien[i]["vorschau"]
                       and dateien[i]["schoen"]]
            if len(schoene) >= 4 or len(schoene) > len(bilder) / 3:
                bilder = schoene
            vorhanden = [sha for sha in bilder if dateien[kennung_id.get(sha, -1)]["schnell"]] \
                if all(sha in kennung_id for sha in bilder) else []
            if len(vorhanden) >= min(4, len(bilder)):
                bilder = vorhanden
            probe = [bilder[int((k + 0.5) * len(bilder) / 4)] for k in range(4)] if len(bilder) >= 4 else bilder
            teile = o.split("/")
            for k in range(1, len(teile) + 1):
                p = "/".join(teile[:k])
                zaehler[p] = zaehler.get(p, 0) + len(ids)
                liste = kandidaten.setdefault(p, [])
                if len(liste) < 60:
                    liste.extend(probe[:4] if k == len(teile) else probe[1:3])
        titel = {}
        for p, liste in kandidaten.items():
            titel[p] = [liste[int((k + 0.5) * len(liste) / 4)] for k in range(4)] if len(liste) >= 4 else liste
        import random
        alle = sorted({sha for liste in titel.values() for sha in liste})
        self.startbilder = random.Random(len(alle)).sample(alle, min(64, len(alle)))
        self.dateien, self.ordner, self.zaehler, self.titelbild = dateien, ordner, zaehler, titel
        self.sha_ordner, self.kennung_id = sha_ordner, kennung_id
        self.weg_dateien, self.weg_kennung = weg_dateien, weg_kennung
        gesehen = set()
        self.quizbilder = []
        for i, d in dateien.items():
            if (d["art"] == "bild" and d["vorschau"] and d["schoen"] and d["sha"] not in gesehen
                    and not (d["ordner"].endswith("/" + REST) or f"/{REST}/" in d["ordner"]) and quiz_jahr(d)):
                gesehen.add(d["sha"])
                self.quizbilder.append(i)

    def quiz_item(self, ausser_ordner: str = "") -> dict | None:
        """Zufälliges Foto mit verlässlichem Jahr, möglichst nicht aus dem gerade laufenden Ordner."""
        import random
        pool = [i for i in self.quizbilder if not self.dateien[i]["ordner"].startswith(ausser_ordner)] \
            if ausser_ordner else self.quizbilder
        pool = pool or self.quizbilder
        if not pool:
            return None
        d = self.dateien[random.choice(pool)]
        it = dict(id=d["id"], sha=d["sha"], art="bild", aufnahme=d["aufnahme"], datum=_datum_text(d["aufnahme"]),
                  dauer=None, ordner=d["ordner"], titel=None, jahr=str(quiz_jahr(d)), quelle=d["quelle"])
        self._gesichter([it])
        return it

    def datei(self, id_: int) -> dict | None:
        """Eine Datei – auch eine aussortierte, die noch am Ort liegt (für die Nachlese)."""
        return self.dateien.get(id_) or self.weg_dateien.get(id_)

    def finden(self, sha: str) -> dict | None:
        i = self.kennung_id.get(sha)
        return self.dateien.get(i) if i is not None else self.weg_dateien.get(self.weg_kennung.get(sha, -1))

    def weg_aendern(self, sha: str, weg: bool):
        """Aussortieren bzw. Zurücknehmen sofort in Zählern und Mosaiken berücksichtigen."""
        if (sha in self.weg) == weg:
            return
        (self.weg.add if weg else self.weg.discard)(sha)
        if not weg:
            self.geladen = 0          # zurückgenommene Dateien beim nächsten Blick wieder einlesen
        for o in self.sha_ordner.get(sha, []):
            if o.endswith("/" + REST) or f"/{REST}/" in o:
                continue
            teile = o.split("/")
            for k in range(1, len(teile) + 1):
                p = "/".join(teile[:k])
                self.zaehler[p] = self.zaehler.get(p, 0) + (-1 if weg else 1)
                if weg and sha in self.titelbild.get(p, []):
                    self.titelbild[p] = [s for s in self.titelbild[p] if s != sha]

    def ansicht(self, pfad: str) -> dict:
        """Unterordner eines Ordners für den Ordner-Browser. Solange der Katalog noch auflistet, erscheinen auch
        Ordner, deren Fotos noch nicht gelesen sind (ohne Vorschau, mit der bisher gefundenen Anzahl)."""
        self.laden()
        gelistet = dict(self.katalog.ordner_zahl)
        offen = set(self.katalog.ordner_offen)

        def anzahl(p):
            return max(self.zaehler.get(p, 0), gelistet.get(p, 0))

        def sichtbar(p):
            if p.endswith("/" + REST) or f"/{REST}/" in p:     # Aussortiertes bleibt im Browser verborgen
                return False
            return anzahl(p) > 0 or p in offen

        alle = {p for p, n in self.zaehler.items() if n > 0} | {p for p in gelistet if sichtbar(p)}
        wurzeln = [w for w in self.wurzeln if w in alle]
        if pfad not in alle:
            pfad = wurzeln[0] if len(wurzeln) == 1 else ""
        if not pfad:
            kinder, eltern = wurzeln, None
        else:
            kinder = sorted({p for p in alle if p.startswith(pfad + "/") and "/" not in p[len(pfad) + 1:]},
                            key=str.lower)
            if pfad in wurzeln:
                eltern = "" if len(wurzeln) > 1 else None
            else:
                eltern = pfad.rsplit("/", 1)[0]
        return dict(pfad=pfad, name=pfad.rsplit("/", 1)[-1] if pfad else "Alle Ordner", eltern=eltern,
                    anzahl=anzahl(pfad) if pfad else sum(anzahl(w) for w in wurzeln),
                    waehlbar=self.zaehler.get(pfad, 0) > 0 if pfad else bool(wurzeln),
                    unterordner=[dict(pfad=k, name=k.rsplit("/", 1)[-1], anzahl=anzahl(k),
                                      waehlbar=self.zaehler.get(k, 0) > 0,
                                      mosaik=self.titelbild.get(k, [])) for k in kinder])

    def show(self, pfad: str) -> list[dict]:
        """Alle Dateien unter pfad, je Ordner ein Block, Blöcke chronologisch."""
        self.laden()
        bloecke = []
        for o, ids in self.ordner.items():
            if not (o == pfad or o.startswith(pfad + "/")) or o.endswith("/" + REST) or f"/{REST}/" in o:
                continue
            start = next((self.dateien[i]["aufnahme"] for i in ids if self.dateien[i]["aufnahme"]), None)
            bloecke.append((start or "9999", o, ids))
        bloecke.sort()
        gesehen, liste = set(), []
        for _, o, ids in bloecke:
            erster = True
            for i in ids:
                d = self.dateien[i]
                if d["sha"] in gesehen or d["sha"] in self.weg:   # Ordnertitel kommt so aufs erste verbliebene Bild
                    continue
                gesehen.add(d["sha"])
                liste.append(dict(id=i, sha=d["sha"], art=d["art"], aufnahme=d["aufnahme"],
                                  datum=_datum_text(d["aufnahme"]), dauer=d["dauer"], ordner=o,
                                  titel=self._titel(o) if erster else None,
                                  jahr=(d["aufnahme"] or "")[:4], quelle=d["quelle"]))
                erster = False
        self._gesichter(liste)
        return liste

    @staticmethod
    def _titel(ordner: str) -> str:
        """Ordnername für die Einblendung: „2025-07-16 Urlaub Italien“ -> „2025-07 Urlaub Italien“,
        „2025-07“ -> „§2025-07“ (die Seiten machen daraus „Juli 2025“ / „July 2025“), „07 Urlaub Tirol“ im Ordner 2024 ->
        „2024-07 Urlaub Tirol“."""
        teile = ordner.split("/")
        blatt = teile[-1]
        jahr = next((t[:4] for t in reversed(teile[:-1]) if re.match(r"\d{4}", t)), "")
        m = re.fullmatch(r"(\d{4})-(\d\d)(?:-\d\d)?(?:\s+(.*))?", blatt) or \
            (re.fullmatch(r"()(\d\d)(?:\s+(.*))?", blatt) if jahr else None)
        if m and 1 <= int(m.group(2)) <= 12:
            j = m.group(1) or jahr
            rest = (m.group(3) or "").strip()
            return f"{j}-{m.group(2)} {rest}" if rest else f"§{j}-{m.group(2)}"   # reiner Monatsordner: Seite schreibt „Juli 2025“ in ihrer Sprache
        if re.match(r"\d{4}", blatt) or not jahr:
            return blatt
        return f"{jahr} · {blatt}"

    def _gesichter(self, liste: list[dict]):
        """Gesichter nur, wenn die Fotoanalyse angebunden ist; sonst zielt Ken-Burns auf einen Punkt nahe der Mitte."""
        if not self.analyse.aktiv:
            return
        nach_a = {}
        for d in liste:
            a_sha = self.dateien[d["id"]]["a_sha"]
            if d["art"] == "bild" and a_sha:
                nach_a.setdefault(a_sha, []).append(d)
        for a_sha, rahmen in self.analyse.gesichter(list(nach_a)).items():
            for d in nach_a[a_sha]:
                d["gesichter"] = rahmen


# ---------------------------------------------------------------- Medien: Fernsehbilder und Videos
class Medien:
    def __init__(self, daten: Path, quellen: Path, bestand: Bestand):
        self.cache = daten / "cache"
        self.cache.mkdir(exist_ok=True)
        self.klein_ordner = self.cache / "klein"
        self.klein_ordner.mkdir(exist_ok=True)
        self.quellen, self.bestand = quellen, bestand
        self.pool = ThreadPoolExecutor(3)
        self.laufend: dict[str, asyncio.Future] = {}
        from . import programme
        self.ffmpeg = programme.ffmpeg()
        self.drehung: dict[str, int] = {}      # sha -> Grad im Uhrzeigersinn (vom Spielleiter gedreht)
        self.gamma: dict[str, float] = {}      # sha -> Aufhellung (>1 heller, <1 dunkler), über die Gammakurve

    def ziel(self, d: dict, poster=False) -> Path:
        if poster:
            return self.cache / (d["sha"] + ".poster.jpg")
        if d["art"] == "video":
            return self.cache / (d["sha"] + ".mp4")
        return self.cache / (d["sha"] + self._zusatz(d["sha"]) + ".jpg")

    def _zusatz(self, sha: str) -> str:
        grad, g = self.drehung.get(sha, 0), self.gamma.get(sha, 1.0)
        return (f".r{grad}" if grad else "") + (f".g{round(g * 100)}" if abs(g - 1) > 0.01 else "")

    def _bearbeiten(self, bild: Image.Image, sha: str) -> Image.Image:
        grad, g = self.drehung.get(sha, 0), self.gamma.get(sha, 1.0)
        if grad:
            bild = bild.rotate(-grad, expand=True)
        if abs(g - 1) > 0.01:
            kurve = [round(255 * (i / 255) ** (1 / g)) for i in range(256)]
            bild = bild.convert("RGB").point(kurve * 3)
        return bild

    def grund_klein(self, d: dict, erzeugen=True) -> Path | None:
        """Unbearbeitetes kleines Vorschaubild (ca. 720 px): eigenes, sonst das der Fotoanalyse, sonst die
        EXIF-Miniatur; fehlt alles, wird es aus dem Original erzeugt."""
        for p in (self.klein_ordner / f"{d['sha']}.jpg", self.bestand.analyse.vorschau(d.get("a_sha"))):
            if p and p.exists():
                return p
        if d["art"] == "video":
            return self.ziel(d, poster=True) if self.ziel(d, poster=True).exists() else None
        if erzeugen:
            return self._klein_erzeugen(d)
        mini = self.bestand.mini / f"{d['sha']}.jpg"
        return mini if mini.exists() else None

    def _klein_erzeugen(self, d: dict) -> Path:
        ziel = self.klein_ordner / f"{d['sha']}.jpg"
        with Image.open(self.quellen / d["pfad"]) as roh:
            roh.draft("RGB", (1440, 1440))      # JPEG: gleich verkleinert dekodieren, spart Zeit
            bild = ImageOps.exif_transpose(roh).convert("RGB")
        bild.thumbnail((720, 720), Image.LANCZOS)
        bild.save(ziel, "JPEG", quality=85)
        return ziel

    def klein(self, d: dict) -> Path:
        """Kleines Vorschaubild, gedreht wie vom Spielleiter festgelegt (fürs Handy und den Hintergrund)."""
        quelle = self.grund_klein(d)
        zusatz = self._zusatz(d["sha"])
        if not zusatz:
            return quelle
        ziel = self.cache / f"{d['sha']}.k{zusatz}.jpg"
        if not ziel.exists():
            with Image.open(quelle) as b:
                self._bearbeiten(b, d["sha"]).save(ziel, "JPEG", quality=85)
        return ziel

    def wach_video(self) -> Path:
        """Winziges, stummes Video in Endlosschleife: hält Handys ohne Wake-Lock-Schnittstelle wach."""
        ziel = self.cache / "wach.mp4"
        if not ziel.exists():
            subprocess.run([self.ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=2:r=10",
                            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-shortest", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "16k", "-movflags", "+faststart", str(ziel)],
                           capture_output=True, timeout=60)
        return ziel

    def _poster(self, d: dict, ziel: Path):
        """Standbild eines Videos fürs Handy und den unscharfen Hintergrund am Fernseher."""
        tmp = ziel.with_suffix(".tmp.jpg")
        for sek in ("1", "0"):
            r = subprocess.run([self.ffmpeg, "-y", "-v", "error", "-ss", sek, "-i", str(self.quellen / d["pfad"]),
                                "-frames:v", "1", "-vf", "yadif,scale=trunc(iw*sar/2)*2:ih,scale=720:-2", "-q:v", "4",
                                str(tmp)], capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and tmp.exists() and tmp.stat().st_size:
                tmp.rename(ziel)
                return
        raise RuntimeError(r.stderr[-300:])

    def _bild(self, d: dict, ziel: Path):
        with Image.open(self.quellen / d["pfad"]) as roh:
            bild = ImageOps.exif_transpose(roh).convert("RGB")
        klein = self.klein_ordner / f"{d['sha']}.jpg"
        if not klein.exists():                    # nebenbei die kleine Vorschau fürs Handy sichern
            k = bild.copy()
            k.thumbnail((720, 720), Image.LANCZOS)
            k.save(klein, "JPEG", quality=85)
        bild = self._bearbeiten(bild, d["sha"])
        bild.thumbnail(BILD_MAX, Image.LANCZOS)
        tmp = ziel.with_suffix(".tmp")
        bild.save(tmp, "JPEG", quality=88, optimize=True)
        tmp.rename(ziel)

    def _video(self, d: dict, ziel: Path):
        tmp = ziel.with_suffix(".tmp.mp4")
        vf = "yadif=deint=interlaced,scale=trunc(iw*sar/2)*2:ih,setsar=1,scale='min(1920,iw)':-2"
        r = subprocess.run([self.ffmpeg, "-y", "-v", "error", "-i", str(self.quellen / d["pfad"]),
                            "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(tmp)],
                           capture_output=True, text=True, timeout=4 * 3600)
        if r.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(r.stderr[-500:])
        tmp.rename(ziel)

    async def holen(self, id_: int, poster=False) -> Path:
        d = self.bestand.datei(id_)
        ziel = self.ziel(d, poster)
        if ziel.exists():
            os.utime(ziel)
            return ziel
        schluessel = ziel.name
        f = self.laufend.get(schluessel)
        if f is None:
            arbeit = self._poster if poster else self._video if d["art"] == "video" else self._bild
            f = asyncio.get_running_loop().run_in_executor(self.pool, arbeit, d, ziel)
            self.laufend[schluessel] = f
            f.add_done_callback(lambda _: self.laufend.pop(schluessel, None))
        await asyncio.shield(f)
        return ziel

    def vorbereiten(self, ids: list[int]):
        for i in ids:
            d = self.bestand.dateien.get(i)
            if not d:
                continue
            for poster in ((True, False) if d["art"] == "video" else (False,)):
                if not self.ziel(d, poster).exists():
                    t = asyncio.ensure_future(self.holen(i, poster))
                    t.add_done_callback(lambda t: t.exception())

    def aufraeumen(self):
        dateien = sorted(self.cache.glob("*.*"), key=lambda p: p.stat().st_mtime)
        summe = sum(p.stat().st_size for p in dateien)
        for p in dateien:
            if summe <= CACHE_MAX:
                break
            summe -= p.stat().st_size
            p.unlink(missing_ok=True)


# ---------------------------------------------------------------- Bewertungen
class Bewertungen:
    def __init__(self, daten: Path):
        self.db = daten / "photovoting.db"
        with self._con() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS bewertungen (
                sha TEXT, person TEXT, wert INTEGER, zeit TEXT, pfad TEXT, PRIMARY KEY (sha, person))""")
            con.execute("CREATE TABLE IF NOT EXISTS einstellungen (schluessel TEXT PRIMARY KEY, wert TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS helligkeit (sha TEXT PRIMARY KEY, gamma REAL, person TEXT, zeit TEXT, pfad TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS drehung (sha TEXT PRIMARY KEY, grad INTEGER, person TEXT, zeit TEXT, pfad TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS aussortiert (sha TEXT PRIMARY KEY, person TEXT, zeit TEXT, pfad TEXT)")
            spalten = {r[1] for r in con.execute("PRAGMA table_info(aussortiert)")}
            if "ziel" not in spalten:     # rest = nach „~ Rest“ verschieben, papierkorb = in den Papierkorb des NAS
                con.execute("ALTER TABLE aussortiert ADD COLUMN ziel TEXT DEFAULT 'rest'")
            con.execute("CREATE TABLE IF NOT EXISTS notizen (sha TEXT PRIMARY KEY, text TEXT, person TEXT, zeit TEXT, pfad TEXT)")
            # „noch zu bearbeiten“: vom Spielleiter markiert, um es später am Rechner nachzuarbeiten
            con.execute("CREATE TABLE IF NOT EXISTS markiert (sha TEXT PRIMARY KEY, person TEXT, zeit TEXT, pfad TEXT)")
            # Nachlese: Löschwünsche, die man bewusst abgelehnt hat (gilt bis zu einem neueren Wunsch)
            con.execute("CREATE TABLE IF NOT EXISTS behalten (sha TEXT PRIMARY KEY, person TEXT, zeit TEXT, pfad TEXT)")
            con.execute("""CREATE TABLE IF NOT EXISTS fortsetzen (
                ordner TEXT PRIMARY KEY, sha TEXT, position INTEGER, anzahl INTEGER, zeit TEXT)""")

    def _con(self):
        return sqlite3.connect(self.db, timeout=30)

    def einstellungen(self) -> dict:
        with self._con() as con:
            return {k: json.loads(v) for k, v in con.execute("SELECT schluessel, wert FROM einstellungen")}

    def einstellen(self, werte: dict):
        with self._con() as con:
            con.executemany("INSERT OR REPLACE INTO einstellungen VALUES (?,?)",
                            [(k, json.dumps(v)) for k, v in werte.items()])

    def helligkeiten(self) -> dict[str, float]:
        with self._con() as con:
            return {sha: g for sha, g in con.execute("SELECT sha, gamma FROM helligkeit WHERE abs(gamma - 1) > 0.01")}

    def hell(self, sha: str, gamma: float, person: str, pfad: str):
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO helligkeit VALUES (?,?,?,?,?)",
                        (sha, gamma, person, datetime.now().isoformat(timespec="seconds"), pfad))

    def markierte(self) -> set[str]:
        with self._con() as con:
            return {sha for (sha,) in con.execute("SELECT sha FROM markiert")}

    def markieren(self, sha: str, an: bool, person: str, pfad: str):
        with self._con() as con:
            if an:
                con.execute("INSERT OR REPLACE INTO markiert VALUES (?,?,?,?)",
                            (sha, person, datetime.now().isoformat(timespec="seconds"), pfad))
            else:
                con.execute("DELETE FROM markiert WHERE sha=?", (sha,))

    def notizen(self) -> dict[str, str]:
        with self._con() as con:
            return {sha: t for sha, t in con.execute("SELECT sha, text FROM notizen WHERE text != ''")}

    def notieren(self, sha: str, text: str, person: str, pfad: str):
        """Eine Notiz je Bild: überschreiben; leerer Text löscht sie."""
        with self._con() as con:
            if text:
                con.execute("INSERT OR REPLACE INTO notizen VALUES (?,?,?,?,?)",
                            (sha, text, person, datetime.now().isoformat(timespec="seconds"), pfad))
            else:
                con.execute("DELETE FROM notizen WHERE sha=?", (sha,))

    def drehungen(self) -> dict[str, int]:
        with self._con() as con:
            return {sha: grad for sha, grad in con.execute("SELECT sha, grad FROM drehung WHERE grad != 0")}

    def drehen(self, sha: str, grad: int, person: str, pfad: str):
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO drehung VALUES (?,?,?,?,?)",
                        (sha, grad, person, datetime.now().isoformat(timespec="seconds"), pfad))

    def aussortieren(self, sha: str, person: str, pfad: str, ziel: str = "rest"):
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO aussortiert (sha, person, zeit, pfad, ziel) VALUES (?,?,?,?,?)",
                        (sha, person, datetime.now().isoformat(timespec="seconds"), pfad, ziel))

    def zuruecknehmen(self, sha: str):
        with self._con() as con:
            con.execute("DELETE FROM aussortiert WHERE sha=?", (sha,))

    def behalten(self, sha: str, person: str, pfad: str, an: bool = True):
        with self._con() as con:
            if an:
                con.execute("INSERT OR REPLACE INTO behalten VALUES (?,?,?,?)",
                            (sha, person, datetime.now().isoformat(timespec="seconds"), pfad))
            else:
                con.execute("DELETE FROM behalten WHERE sha=?", (sha,))

    def nachlese_rohdaten(self) -> dict:
        with self._con() as con:
            return dict(
                stimmen=con.execute("SELECT sha, person, wert, zeit, pfad FROM bewertungen ORDER BY zeit").fetchall(),
                markiert=con.execute("SELECT sha, person, zeit, pfad FROM markiert").fetchall(),
                aussortiert=con.execute("SELECT sha, person, zeit, pfad, ziel FROM aussortiert").fetchall(),
                notizen=con.execute("SELECT sha, text, person, zeit, pfad FROM notizen WHERE text != ''").fetchall(),
                behalten=dict(con.execute("SELECT sha, zeit FROM behalten").fetchall()))

    def aussortierte(self) -> set[str]:
        with self._con() as con:
            return {r[0] for r in con.execute("SELECT sha FROM aussortiert")}

    def merken(self, ordner: str, sha: str, position: int, anzahl: int):
        """Wo die Show in diesem Ordner gerade steht, damit man später dort weitermachen kann."""
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO fortsetzen VALUES (?,?,?,?,?)",
                        (ordner, sha, position, anzahl, datetime.now().isoformat(timespec="seconds")))

    def stelle(self, ordner: str):
        with self._con() as con:
            return con.execute("SELECT sha, position FROM fortsetzen WHERE ordner=?", (ordner,)).fetchone()

    def vergessen(self, ordner: str):
        with self._con() as con:
            con.execute("DELETE FROM fortsetzen WHERE ordner=?", (ordner,))

    def setzen(self, sha: str, person: str, wert: int, pfad: str):
        with self._con() as con:
            if wert == 0:
                con.execute("DELETE FROM bewertungen WHERE sha=? AND person=?", (sha, person))
            else:
                con.execute("INSERT OR REPLACE INTO bewertungen VALUES (?,?,?,?,?)",
                            (sha, person, wert, datetime.now().isoformat(timespec="seconds"), pfad))


# ---------------------------------------------------------------- Der Raum: Zustand des Abends
class Raum:
    """Ablauf wie ein Spiel: auswahl (Spielleiter wählt am Handy, der Fernseher fährt mit) -> lobby (QR-Code,
    Teilnehmer erscheinen) -> countdown -> show -> ende. Spielleiter ist, wer sich als Erster angemeldet hat und
    noch verbunden ist; geht er, übernimmt der Nächste."""
    NUR_LEITER = {"ordner", "fokus", "waehlen", "start", "stopp", "weiter", "zurueck", "dauer", "auswahl",
                  "einstellungen", "aussortieren", "zuruecknehmen", "spulen", "drehen", "helligkeit",
                  "helligkeit_vorschau", "anfang", "notiz", "spielmodus", "quiz", "serie_entscheidung",
                  "serie_einzeln", "update_pruefen", "markieren"}
    KENBURNS = (0, 0.5, 1, 1.5)                 # aus, sanft, normal, kräftig

    def __init__(self, bestand: Bestand, medien: Medien, bewertungen: Bewertungen, adresse: str):
        self.bestand, self.medien, self.bewertungen, self.adresse = bestand, medien, bewertungen, adresse
        self.sockets: dict[web.WebSocketResponse, dict] = {}
        self.teilnehmer: list[dict] = []            # in Anmeldereihenfolge: kennung, name
        self.modus = "auswahl"
        self.ordner = ""
        self.fokus = None
        self.show: list[dict] = []
        self.show_pfad = ""
        self.i = 0
        medien.drehung.update(bewertungen.drehungen())
        medien.gamma.update(bewertungen.helligkeiten())
        e = bewertungen.einstellungen()
        self.dauer = int(e.get("dauer", 12))
        self.spielzeit = max(15, min(120, int(e.get("spielzeit", 30))))   # Zeit für Quiz und Serien-Duell
        self.kenburns = float(e.get("kenburns", 1))
        self.anonym = bool(e.get("anonym", True))
        self.weiterlaufen = bool(e.get("weiterlaufen", True))   # am Ordnerende in den nächsten Ordner
        self.notizen_zeigen = bool(e.get("notizen_zeigen", True))
        self.spielmodus = e.get("spielmodus") if e.get("spielmodus") in SPIELMODI else "gemuetlich"
        self.punkte: dict[str, int] = {}            # Spielmodus: kennung -> Punkte des Abends
        self.wertung: dict[int, dict] = {}          # Position -> {kennung: (wert, plus, schnell)}, nach dem Aufdecken
        self.stimmzeit: dict[str, float] = {}       # kennung -> Zeit der (letzten) Stimme zum aktuellen Bild
        self.einig: dict[tuple, int] = {}           # (kennung, kennung) -> gleich gestimmt, für „Gleiche Wellenlänge“
        self.gemeinsam: dict[tuple, int] = {}       # (kennung, kennung) -> beide gestimmt
        self.quiz_alle = int(e.get("quiz_alle", 10)) if int(e.get("quiz_alle", 10)) in QUIZ_ALLE else 10
        self.quiz: dict | None = None               # laufendes Quiz „Wann war das?“
        self.seit_quiz = 0                          # Bilder seit dem letzten Quiz
        self.quizpunkte: dict[str, int] = {}        # kennung -> Punkte aus Quizfragen, für „Zeitreisender“
        self.gezeigt_quelle: dict[str, str] = {}    # sha -> Quelle aller an diesem Abend gezeigten Bilder
        self.serien_an = True                       # Serien-Duell: kommt immer bei jeder erkannten Serie
        ohne = {"rest": "vorschlagen", "papierkorb": "vorschlagen"}.get(e.get("serie_ohne_herz"), e.get("serie_ohne_herz"))
        self.serie_ohne_herz = ohne if ohne in SERIE_OHNE_HERZ else "fragen"
        self.duell_wuensche: dict[str, dict] = {}   # sha -> Löschwünsche aus Serien-Duellen dieses Abends
        self.serie: dict | None = None              # laufendes Serien-Duell (aktueller Show-Eintrag ist eine Serie)
        self.serien_ergebnis: dict[int, dict] = {}  # Position -> ausgewertete Serie (beim Zurückblättern)
        self.serien_herzen: dict[str, int] = {}     # sha -> Herzen aus Serien-Duellen, für „Bester Fotograf“
        self.zoomer: dict[str, float] = {}          # kennung -> seit wann vergrößert (hält das Bild an)
        self.sprache_tv = e.get("sprache_tv") if e.get("sprache_tv") in SPRACHEN else "de"   # Sprache am Fernseher
        self.update_pruefen = e.get("update_pruefen")   # None = noch nicht gefragt
        self.aussen = None                              # Update-Hinweis und Feedback (aussen.py), beim Start gesetzt
        self.notizen: dict[str, str] = bewertungen.notizen()      # sha -> Notiz, eine je Bild
        self.markiert: set[str] = bewertungen.markierte()         # „noch zu bearbeiten“
        self.markiert_abend: dict[str, dict] = {}                  # sha -> Item, heute markiert (Liste am Ende)
        self.rueckschreiber = None                                  # optional: Notizen in die Foto-App übertragen
        self.frist = 0.0
        self.countdown_bis = 0.0
        self.rest = 0.0                             # verbleibende Zeit beim Anhalten
        self.angehalten_von = None
        self.stimmen: dict[str, int] = {}           # kennung -> Wert, für das aktuelle Bild
        self.letzte_stimme = 0.0
        self.abend: dict[int, dict[str, int]] = {}  # Position -> Stimmen, für die Auswertung am Ende
        self.abend_alt: list = []                   # (Item, Stimmen) aus vorher durchlaufenen Ordnern
        self.gezeigt_vorher = 0                     # Bilder in vorher durchlaufenen Ordnern
        self.ende = None
        self.fortsetzung = None                     # gemerkte Stelle im gewählten Ordner: Index in self.show
        self.start_bei = 0

    # -- Hilfen
    def _anwesend(self) -> set[str]:
        return {s["kennung"] for s in self.sockets.values() if s["rolle"] == "handy" and s.get("kennung")
                and any(t["kennung"] == s["kennung"] for t in self.teilnehmer)}

    def _leiter(self) -> str | None:
        anwesend = self._anwesend()
        return next((t["kennung"] for t in self.teilnehmer if t["kennung"] in anwesend), None)

    def _name(self, kennung: str | None) -> str | None:
        return next((t["name"] for t in self.teilnehmer if t["kennung"] == kennung), None)

    def _item(self, k: int | None) -> dict | None:
        if k is None or not (0 <= k < len(self.show)):
            return None
        d = dict(self.show[k])
        if d["art"] == "serie":
            d["mitglieder"] = [self._item_aus(m) for m in d["mitglieder"]]
            d.update(drehung=0, gamma=1.0, notiz="", url=d["mitglieder"][0]["url"], klein=d["mitglieder"][0]["klein"])
            return d
        grad = self.medien.drehung.get(d["sha"], 0) if d["art"] == "bild" else 0
        d["drehung"] = grad
        d["gamma"] = round(self.medien.gamma.get(d["sha"], 1.0), 2) if d["art"] == "bild" else 1.0
        d["notiz"] = self.notizen.get(d["sha"], "")
        d["markiert"] = d["sha"] in self.markiert
        stand = f"d={grad}&g={d['gamma']}"
        d["url"] = f"/video/{d['id']}.mp4" if d["art"] == "video" else f"/bild/{d['id']}.jpg?{stand}"
        if grad and d.get("gesichter"):
            d["gesichter"] = [_gesicht_drehen(g, grad) for g in d["gesichter"]]
        d["klein"] = (f"/poster/{d['id']}.jpg" if d["art"] == "video" else
                      f"/klein/{d['id']}.jpg?{stand}" if grad or d["gamma"] != 1.0 else f"/vorschau/{d['sha']}.jpg")
        return d

    def _item_aus(self, d: dict) -> dict:
        """Wie _item, aber für ein Bild, das nicht in der Show-Liste steht (Quizbild)."""
        alt = self.show
        try:
            self.show = [d]
            return self._item(0)
        finally:
            self.show = alt

    def _anzeigedauer(self, k: int) -> float:
        d = self.show[k]
        if d["art"] == "serie":   # Zeit zum Durchblättern; früher weiter, sobald alle „Fertig“ gedrückt haben
            return max(self.spielzeit, 10 * len(d["mitglieder"])) + (TITEL_EXTRA if d["titel"] else 0)
        if d["art"] == "video":   # großzügig, bis der Fernseher meldet, dass das Video wirklich läuft
            return (d["dauer"] or VIDEO_UNBEKANNT) + 90
        return self.dauer + (TITEL_EXTRA if d["titel"] else 0)

    def zustand(self, fuer: dict) -> dict:
        anwesend, leiter = self._anwesend(), self._leiter()
        z = dict(typ="zustand", version=VERSION, programm=__version__, modus=self.modus, dauer=self.dauer, adresse=self.adresse,
                 spielzeit=self.spielzeit,
                 kenburns=self.kenburns, anonym=self.anonym, weiterlaufen=self.weiterlaufen,
                 notizen_zeigen=self.notizen_zeigen,
                 katalog=dict(phase=self.bestand.katalog.stand["phase"], gelistet=self.bestand.katalog.stand["gelistet"],
                              offen=self.bestand.katalog.stand["offen"]),
                 alte_fernseher=sum(1 for i in self.sockets.values() if i["rolle"] == "tv" and i.get("seite") != VERSION),
                 leiter=self._name(leiter),
                 spielmodus=self.spielmodus, quiz_alle=self.quiz_alle,
                 serie_ohne_herz=self.serie_ohne_herz, sprache_tv=self.sprache_tv,
                 teilnehmer=[dict(name=t["name"], da=t["kennung"] in anwesend,
                                  gestimmt=t["kennung"] in (self.serie["fertig"] if self.serie else self.stimmen),
                                  zoomt=t["kennung"] in self.zoomer,
                                  leiter=t["kennung"] == leiter, punkte=self.punkte.get(t["kennung"]))
                             for t in self.teilnehmer],
                 angehalten_von=self.angehalten_von)
        if self.modus == "auswahl":
            z["ordner"] = self.bestand.ansicht(self.ordner)
            z["fokus"] = self.fokus
            if not leiter:
                z["startbilder"] = self.bestand.startbilder
        elif self.modus in ("lobby", "countdown"):
            z["gewaehlt"] = dict(pfad=self.show_pfad, name=self.bestand._titel(self.show_pfad),
                                 anzahl=self.bestand.zaehler.get(self.show_pfad, 0),
                                 mosaik=self.bestand.titelbild.get(self.show_pfad, []))
            z["countdown"] = max(0.0, self.countdown_bis - time.monotonic())
            if self.fortsetzung is not None:
                d = self.show[self.fortsetzung]
                z["gewaehlt"]["fortsetzung"] = dict(position=self.fortsetzung + 1, anzahl=len(self.show),
                                                    datum=d["datum"], aufnahme=d["aufnahme"],
                                                    titel=self.bestand._titel(d["ordner"]))
        elif self.modus == "show":
            z.update(item=self._item(self.i), position=[self.i + 1, len(self.show)], show_pfad=self.show_pfad,
                     vorlauf=[self._item(k) for k in range(self.i + 1, min(self.i + 4, len(self.show)))],
                     rest=max(0.0, self.frist - time.monotonic()) if not self.angehalten_von else self.rest,
                     aufdeckung=None if self.quiz else self._aufdeckung(), quiz=self._quiz_zustand(),
                     serie=None if self.quiz else self._serie_zustand())
            if self.quiz:     # das Quizbild ersetzt das aktuelle Bild, ohne Datum, Titel und Notiz
                q = self.quiz["item"]
                z["item"] = dict(self._item_aus(q), datum="", titel=None, notiz="", jahr="", quelle="")
        elif self.modus == "ende":
            z["ende"] = self.ende
        if fuer.get("kennung"):
            w = self.wertung.get(self.i, {}).get(fuer["kennung"]) if self.modus == "show" else None
            z["ich"] = dict(kennung=fuer["kennung"], name=self._name(fuer["kennung"]),
                            stimme=self.stimmen.get(fuer["kennung"], 0), leiter=fuer["kennung"] == leiter,
                            punkte=self.punkte.get(fuer["kennung"]), plus=(w[1] + w[2]) if w else None,
                            quiz_tipp=self.quiz["antworten"].get(fuer["kennung"]) if self.quiz else None,
                            serie=self.serie["stimmen"].get(fuer["kennung"], {}) if self.serie else None,
                            serie_fertig=fuer["kennung"] in self.serie["fertig"] if self.serie else None)
            if self.aussen and z["ich"]["name"]:
                z["ich"]["meldungen"] = self.aussen.meldungen(z["ich"]["name"])
            if self.aussen and z["ich"]["leiter"]:
                z["ich"]["update"] = self.aussen.update_zustand()
                z["ich"]["update_frage"] = self.update_pruefen is None
                z["ich"]["update_pruefen"] = bool(self.update_pruefen)
            if z["ich"]["leiter"] and self.modus == "show" and not self.quiz and not self.serie and \
                    (self.spielmodus != "geschmack" or self.i in self.wertung):
                z["ich"]["loeschvorschlaege"] = [self._name(c) for c, w in self.stimmen.items() if w == -2]
        return z

    def _aufdeckung(self) -> list | None:
        """Spielmodus: aufgedeckte Stimmen zum aktuellen Bild in Anmeldereihenfolge, sonst None (noch verdeckt)."""
        w = self.wertung.get(self.i)
        if w is None:
            return None
        return [dict(name=t["name"], wert=w[t["kennung"]][0], plus=w[t["kennung"]][1], schnell=w[t["kennung"]][2])
                for t in self.teilnehmer if t["kennung"] in w]

    async def _aufdecken(self) -> bool:
        """Spielmodus „Familiengeschmack“: alle Stimmen gleichzeitig aufdecken und werten. Jede Stimme bekommt so
        viele Punkte, wie andere gleich gestimmt haben; die schnellste Stimme mit mindestens einem Punkt +1.
        Gibt False zurück, wenn es nichts aufzudecken gibt (anderer Modus, schon aufgedeckt, keine Stimmen)."""
        if self.spielmodus != "geschmack" or self.i in self.wertung or not self.stimmen:
            return False
        s = dict(self.stimmen)
        plus = {c: sum(1 for d, v in s.items() if d != c and v == w) for c, w in s.items()}
        treffer = [c for c in s if plus[c] > 0]
        schnell = min(treffer, key=lambda c: self.stimmzeit.get(c, 0)) if treffer else None
        self.wertung[self.i] = {c: (w, plus[c], 1 if c == schnell else 0) for c, w in s.items()}
        for c in s:
            self.punkte[c] = self.punkte.get(c, 0) + plus[c] + (1 if c == schnell else 0)
        namen = sorted(s)
        for a_i, a in enumerate(namen):
            for b in namen[a_i + 1:]:
                self.gemeinsam[(a, b)] = self.gemeinsam.get((a, b), 0) + 1
                if s[a] == s[b]:
                    self.einig[(a, b)] = self.einig.get((a, b), 0) + 1
        for c, w in s.items():            # Herzen und Tränen fliegen jetzt alle auf einmal
            await self.ereignis(dict(typ="stimme", name=self._name(c), wert=w))
        self.frist = time.monotonic() + AUFDECKEN
        return True

    # -- Serien-Duell: Fotos einer Serie nebeneinander, alle wählen aus, was bleibt
    def _mit_serien(self, liste: list[dict]) -> list[dict]:
        """Aufeinanderfolgende Fotos im selben Ordner, je höchstens SERIE_SEK auseinander – auch von verschiedenen
        Geräten (z. B. zwei Leute fotografieren gleichzeitig die Bühne) –, zu einem Show-Eintrag „serie“ bündeln
        (längere Serien in Stücke zu SERIE_MAX). Passt es nicht, klickt der Spielleiter die Serie weg."""
        if not self.serien_an:
            return liste

        def zeit(d):
            try:
                return datetime.fromisoformat(d["aufnahme"])
            except (TypeError, ValueError):
                return None
        neu, i = [], 0
        while i < len(liste):
            d, gruppe = liste[i], [liste[i]]
            if d["art"] == "bild" and zeit(d):
                for e in liste[i + 1:]:
                    t0, t1 = zeit(gruppe[-1]), zeit(e)
                    if (e["art"] != "bild" or e["ordner"] != d["ordner"] or not t1
                            or abs((t1 - t0).total_seconds()) > SERIE_SEK):
                        break
                    gruppe.append(e)
            if len(gruppe) < 2:
                neu.append(d)
            else:
                for t in range(0, len(gruppe), SERIE_MAX):
                    teil = gruppe[t:t + SERIE_MAX]
                    neu.append(teil[0] if len(teil) == 1 else
                               dict(teil[0], art="serie", dauer=None, mitglieder=teil))
            i += len(gruppe)
        return neu

    def _serie_zustand(self) -> dict | None:
        sr = self.serie
        if not sr:
            return None
        shas = [m["sha"] for m in self.show[sr["k"]]["mitglieder"]]
        z = dict(phase=sr["phase"], fertig=[self._name(c) for c in sr["fertig"]],
                 rest=max(0.0, self.frist - time.monotonic()) if not self.angehalten_von else self.rest)
        if sr["phase"] == "ergebnis" or self.spielmodus != "geschmack":   # im Spielmodus verdeckt bis zum Ende
            z["zaehlung"] = {sha: dict(herzen=sum(1 for st in sr["stimmen"].values() if st.get(sha) == 2),
                                       weg=sum(1 for st in sr["stimmen"].values() if st.get(sha) == -1)) for sha in shas}
        if sr["phase"] == "ergebnis":
            z["ergebnis"] = sr["ergebnis"]
        return z

    def _serie_auswerten(self):
        """Meiste Herzen -> Krone. Während der Show wird nichts aussortiert: „weg“ ist ein Löschwunsch der Person,
        Bilder ohne Herz bekommen je nach Einstellung einen Löschwunsch, bleiben, oder der Spielleiter entscheidet.
        Entschieden wird in der Nachlese. Ohne ein einziges Herz gibt es keine Bilder „ohne Herz“."""
        sr = self.serie
        if not sr or sr["phase"] != "wahl":
            return
        mitglieder = self.show[sr["k"]]["mitglieder"]
        waehler = [c for c, st in sr["stimmen"].items() if st]
        herzen = {m["sha"]: sum(1 for c in waehler if sr["stimmen"][c].get(m["sha"]) == 2) for m in mitglieder}
        weg = [m["sha"] for m in mitglieder
               if waehler and all(sr["stimmen"][c].get(m["sha"]) == -1 for c in waehler)]
        krone = max(herzen, key=lambda s: herzen[s]) if max(herzen.values(), default=0) > 0 else None
        ohne = [m["sha"] for m in mitglieder if krone and not herzen[m["sha"]] and m["sha"] not in weg]
        for m in mitglieder:
            self.serien_herzen[m["sha"]] = herzen[m["sha"]]
        entscheidung = None
        if ohne:
            entscheidung = self.serie_ohne_herz if self.serie_ohne_herz != "fragen" else None
            if entscheidung == "vorschlagen":
                for m in mitglieder:
                    if m["sha"] in ohne:
                        self._duell_wunsch(m, "Serien-Duell", True)
        sr["ergebnis"] = dict(krone=krone, weg=weg, ohne_herz=ohne, entscheidung=entscheidung,
                              offen=bool(ohne) and entscheidung is None)
        sr["phase"] = "ergebnis"
        self.serien_ergebnis[sr["k"]] = sr
        self.frist = time.monotonic() + (60 if sr["ergebnis"]["offen"] else SERIE_ERGEBNIS)

    def _serie_einzeln(self):
        """Spielleiter klickt die Serie weg: die Bilder kommen einzeln nacheinander wie sonst auch."""
        sr = self.serie
        if not sr or sr["phase"] != "wahl":
            return
        k, mitglieder = sr["k"], self.show[sr["k"]]["mitglieder"]
        n = len(mitglieder) - 1
        verschieben = lambda d: {(p + n if p > k else p): v for p, v in d.items() if p != k}
        self.abend, self.wertung = verschieben(self.abend), verschieben(self.wertung)
        self.serien_ergebnis = {(p + n if p > k else p): dict(v, k=p + n if p > k else p)
                                for p, v in self.serien_ergebnis.items() if p != k}
        self.show[k:k + 1] = mitglieder
        self.serie = None
        self._zeigen(k)

    def _serie_entscheiden(self, wahl: str, person: str):
        sr = self.serie
        if not sr or sr["phase"] != "ergebnis" or not sr["ergebnis"]["offen"] or wahl not in ("behalten", "vorschlagen"):
            return
        if wahl == "vorschlagen":
            for m in self.show[sr["k"]]["mitglieder"]:
                if m["sha"] in sr["ergebnis"]["ohne_herz"]:
                    self._duell_wunsch(m, person, True)
        sr["ergebnis"].update(entscheidung=wahl, offen=False)
        self.frist = time.monotonic() + 3

    def _duell_wunsch(self, d: dict, person: str, an: bool):
        """Löschwunsch aus dem Serien-Duell: gespeichert als Stimme −2 wie ein Wisch nach unten, für die Nachlese
        und die Zusammenfassung am Ende der Show."""
        w = self.duell_wuensche.setdefault(d["sha"], dict(d=d, wer=[]))
        if an and person not in w["wer"]:
            w["wer"].append(person)
            self.bewertungen.setzen(d["sha"], person, -2, self.bestand.dateien[d["id"]]["pfad"])
        elif not an and person in w["wer"]:
            w["wer"].remove(person)
            self.bewertungen.setzen(d["sha"], person, 0, self.bestand.dateien[d["id"]]["pfad"])
        if not w["wer"]:
            del self.duell_wuensche[d["sha"]]

    # -- Quiz „Wann war das?“: ein Foto aus einer ganz anderen Zeit des Archivs, alle schätzen das Jahr
    def _quiz_zustand(self) -> dict | None:
        q = self.quiz
        if not q:
            return None
        z = dict(art="wann", von=q["von"], bis=q["bis"], aufgedeckt=q["aufgedeckt"],
                 rest=max(0.0, self.frist - time.monotonic()) if not self.angehalten_von else self.rest,
                 geantwortet=[self._name(c) for c in q["antworten"]])
        if q["aufgedeckt"]:
            z.update(loesung=q["jahr"], datum=q["item"]["datum"], aufnahme=q["item"]["aufnahme"],
                     ordner=self.bestand._titel(q["item"]["ordner"]),
                     ergebnis=[dict(name=t["name"], tipp=q["antworten"][t["kennung"]], plus=q["plus"][t["kennung"]])
                               for t in self.teilnehmer if t["kennung"] in q["antworten"]])
        return z

    def _quiz_starten(self, danach: int) -> bool:
        """Quiz starten; danach geht es mit Bild Nr. danach weiter. False, wenn es kein passendes Foto gibt."""
        if self.spielmodus != "geschmack" or self.quiz:
            return False
        it, self.quiz_naechstes = getattr(self, "quiz_naechstes", None), None
        if not it or it["id"] not in self.bestand.dateien:
            it = self.bestand.quiz_item(ausser_ordner=self.show_pfad)
        if not it:
            return False
        jahre = [quiz_jahr(self.bestand.dateien[i]) for i in self.bestand.quizbilder]
        self.quiz = dict(item=it, jahr=int(it["jahr"]), von=min(jahre), bis=max(datetime.now().year, max(jahre)),
                         antworten={}, plus={}, aufgedeckt=False, danach=danach, letzte=0.0)
        self.seit_quiz = 0
        self.frist = time.monotonic() + self.spielzeit
        self.angehalten_von = None
        self.medien.vorbereiten([it["id"]])
        return True

    def _quiz_aufdecken(self):
        q = self.quiz
        if not q or q["aufgedeckt"]:
            return
        for c, tipp in q["antworten"].items():
            abstand = abs(tipp - q["jahr"])
            p = QUIZ_PUNKTE[abstand] if abstand < len(QUIZ_PUNKTE) else 0
            q["plus"][c] = p
            self.punkte[c] = self.punkte.get(c, 0) + p
            self.quizpunkte[c] = self.quizpunkte.get(c, 0) + p
        q["aufgedeckt"] = True
        self.frist = time.monotonic() + QUIZ_ERGEBNIS

    def _quiz_ende(self):
        q, self.quiz = self.quiz, None
        if q:
            self._zeigen(min(q["danach"], len(self.show) - 1))

    async def ereignis(self, m: dict):
        """Kurzes Ereignis an alle Fernseher, z. B. eine Stimme mit Namen (nur wenn nicht anonym)."""
        for ws, info in list(self.sockets.items()):
            if info["rolle"] == "tv":
                try:
                    await ws.send_str(json.dumps(m))
                except Exception:
                    self.sockets.pop(ws, None)

    async def senden(self):
        for ws, info in list(self.sockets.items()):
            try:
                await ws.send_str(json.dumps(self.zustand(info)))
            except Exception:
                self.sockets.pop(ws, None)

    # -- Ablauf
    def _zeigen(self, k: int):
        self.i = k
        self.stimmen = dict(self.abend.get(k, {}))
        self.stimmzeit = {}
        self.zoomer = {}
        self.seit_quiz += 1
        for m in self.show[k].get("mitglieder") or [self.show[k]]:
            self.gezeigt_quelle[m["sha"]] = m.get("quelle") or ""
        self.serie = None
        if self.show[k]["art"] == "serie":
            self.serie = self.serien_ergebnis.get(k) or dict(k=k, stimmen={}, fertig=set(), phase="wahl", ergebnis=None)
        self.frist = time.monotonic() + self._anzeigedauer(k)
        self.angehalten_von = None
        voraus = self.show[k:k + 6] + [d for d in self.show[k + 6:k + 20] if d["art"] == "video"]
        self.medien.vorbereiten([m["id"] for d in voraus for m in (d.get("mitglieder") or [d])])
        # Quizbild schon vorab holen: sonst erscheint es am Fernseher erst Sekunden nach der Frage
        if self.spielmodus == "geschmack" and not self.quiz and not getattr(self, "quiz_naechstes", None):
            self.quiz_naechstes = self.bestand.quiz_item(ausser_ordner=self.show_pfad)
            if self.quiz_naechstes:
                self.medien.vorbereiten([self.quiz_naechstes["id"]])
        try:
            self.bewertungen.merken(self.show_pfad, self.show[k]["sha"], k, len(self.show))
        except sqlite3.Error as e:
            print("Diaschau-Stelle:", e, flush=True)

    def waehlen(self, pfad: str):
        if pfad not in self.bestand.zaehler:
            return
        self.show_pfad, self.modus = pfad, "lobby"
        self.quiz_naechstes = None                 # neu wählen, nicht aus dem neuen Ordner
        self.bestand.katalog.vorziehen(pfad)      # noch nicht gelesene Dateien dieses Ordners zuerst lesen
        weg = self.bewertungen.aussortierte()
        self.show = self._mit_serien([d for d in self.bestand.show(pfad) if d["sha"] not in weg])
        self.serien_ergebnis = {}
        self.medien.aufraeumen()
        self.fortsetzung = None
        gemerkt = self.bewertungen.stelle(pfad)
        if gemerkt:
            sha, pos = gemerkt
            k = next((j for j, d in enumerate(self.show) if d["sha"] == sha), pos)
            if 0 < k < len(self.show):
                self.fortsetzung = k
        start = self.fortsetzung or 0
        self.medien.vorbereiten([d["id"] for d in self.show[start:start + 5]])   # schon holen, solange alle warten

    def weiter(self, schritt=1):
        k = max(0, self.i + schritt)
        if schritt > 1 and k >= len(self.show):   # großer Sprung: auf dem letzten Bild landen, nicht beenden
            k = len(self.show) - 1
        if (schritt == 1 and k < len(self.show) and self.spielmodus == "geschmack" and self.quiz_alle
                and self.seit_quiz >= self.quiz_alle and self._quiz_starten(danach=k)):
            return
        if k >= len(self.show) and self.weiterlaufen and self._naechster_ordner():
            return
        if k >= len(self.show):
            self._beenden()
        else:
            self._zeigen(k)

    def _naechster_ordner(self) -> bool:
        """Am Ende eines Ordners nahtlos in den nächsten (Geschwister-, sonst nächsthöheren) Ordner wechseln."""
        pfad = self.show_pfad
        while pfad:
            eltern = pfad.rsplit("/", 1)[0] if "/" in pfad else ""
            if pfad in self.bestand.wurzeln:
                return False
            geschwister = [u["pfad"] for u in self.bestand.ansicht(eltern)["unterordner"]] if eltern else []
            if pfad in geschwister and geschwister.index(pfad) + 1 < len(geschwister):
                naechster = geschwister[geschwister.index(pfad) + 1]
                weg = self.bewertungen.aussortierte()
                show = self._mit_serien([d for d in self.bestand.show(naechster) if d["sha"] not in weg])
                if not show:
                    pfad = naechster
                    continue
                self.bewertungen.vergessen(self.show_pfad)          # alter Ordner ist ganz durch
                self.abend_alt += [(self._item(k), s) for k, s in self.abend.items()]
                self.gezeigt_vorher += len(self.show)
                self.abend, self.show, self.show_pfad, self.wertung = {}, show, naechster, {}
                self.serien_ergebnis = {}
                self._zeigen(0)
                return True
            pfad = eltern
        return False

    def _vorschlaege(self, eintraege: list, namen: dict) -> list[dict]:
        """Bilder mit Löschvorschlag (Wisch nach unten), die noch nicht aussortiert sind – der Spielleiter geht sie
        am Ende durch und entscheidet."""
        aus, gesehen = [], set()
        for item, s in eintraege:
            wer = [namen.get(c, "?") for c, w in s.items() if w == -2]
            if not wer or not item or item.get("art") == "serie" or item["sha"] in gesehen or item["sha"] in self.bestand.weg:
                continue
            gesehen.add(item["sha"])
            aus.append(dict(sha=item["sha"], id=item["id"], klein=item["klein"], art=item["art"], wer=wer))
        for sha, w in self.duell_wuensche.items():   # aus Serien-Duellen
            if sha in gesehen or sha in self.bestand.weg:
                continue
            it = self._item_aus(w["d"])
            gesehen.add(sha)
            aus.append(dict(sha=sha, id=it["id"], klein=it["klein"], art=it["art"], wer=list(w["wer"])))
        return aus

    def _beenden(self, abgebrochen=False):
        namen = {t["kennung"]: t["name"] for t in self.teilnehmer}
        eintraege = self.abend_alt + [(self._item(k), s) for k, s in self.abend.items()]
        herzen = sum(1 for _, s in eintraege for w in s.values() if w == 2)
        je_person = {}
        for _, s in eintraege:
            for c, w in s.items():
                if w == 2:
                    je_person[namen.get(c, "?")] = je_person.get(namen.get(c, "?"), 0) + 1
        bestes, punkte = None, 0
        for item, s in eintraege:
            p = sum(3 if w == 2 else 1 if w == 1 else 0 for w in s.values())
            if p > punkte:
                bestes, punkte = (item, s), p
        if not abgebrochen:
            self.bewertungen.vergessen(self.show_pfad)   # ganz durch: nächstes Mal von vorne
        self.ende = dict(anzahl=self.gezeigt_vorher + len(self.show), gesehen=self.gezeigt_vorher + self.i + 1,
                         herzen=herzen, abgebrochen=abgebrochen, position=self.i + 1,
                         bewertet=sum(len(s) for _, s in eintraege),
                         herzen_je_person=sorted(je_person.items(), key=lambda x: -x[1]),
                         bestes=bestes[0] if bestes else None,
                         bestes_von=[namen.get(c, "?") for c, w in bestes[1].items() if w == 2] if bestes else [],
                         spielmodus=self.spielmodus if self.punkte else None,
                         rangliste=sorted(((namen.get(c, "?"), p) for c, p in self.punkte.items()), key=lambda x: -x[1]),
                         wellenlaenge=self._wellenlaenge(namen),
                         fotograf=self._fotograf(eintraege),
                         vorschlaege=self._vorschlaege(eintraege, namen),
                         markiert=[dict(sha=sha, id=it["id"], klein=it["klein"], art=it["art"],
                                        notiz=self.notizen.get(sha, ""))
                                   for sha, it in self.markiert_abend.items() if sha in self.markiert],
                         zeitreisender=(lambda b: dict(name=namen.get(b[0], "?"), punkte=b[1]) if b and b[1] else None)(
                             max(self.quizpunkte.items(), key=lambda x: x[1], default=None)))
        self.modus = "ende"
        self.angehalten_von = None

    def _fotograf(self, eintraege: list) -> dict | None:
        """„Bester Fotograf des Abends“: Quelle mit den meisten Herzen je gezeigtem Bild (❤ = 1, Liebling = 3),
        nur wenn mindestens zwei Quellen je FOTOGRAF_MIN Bilder hatten."""
        bilder: dict[str, int] = {}
        for q in self.gezeigt_quelle.values():
            if q:
                bilder[q] = bilder.get(q, 0) + 1
        herzen: dict[str, int] = {}
        gezaehlt = set()
        for item, s in eintraege:
            if not item or item["sha"] in gezaehlt or not self.gezeigt_quelle.get(item["sha"]):
                continue
            gezaehlt.add(item["sha"])
            q = self.gezeigt_quelle[item["sha"]]
            herzen[q] = herzen.get(q, 0) + sum(3 if w == 2 else 1 if w == 1 else 0 for w in s.values())
        for sha, h in self.serien_herzen.items():
            q = self.gezeigt_quelle.get(sha)
            if q and sha not in gezaehlt:
                herzen[q] = herzen.get(q, 0) + h
        kandidaten = [(herzen.get(q, 0) / n, herzen.get(q, 0), q, n) for q, n in bilder.items() if n >= FOTOGRAF_MIN]
        if len(kandidaten) < 2:
            return None
        je_bild, h, q, n = max(kandidaten)
        return dict(quelle=q, herzen=h, bilder=n, je_bild=round(je_bild, 2)) if h else None

    def _wellenlaenge(self, namen: dict) -> dict | None:
        """Das Paar, das am häufigsten gleich gestimmt hat (mindestens 3 gemeinsame Bilder)."""
        kandidaten = [(self.einig.get(p, 0) / n, n, p) for p, n in self.gemeinsam.items() if n >= 3]
        if not kandidaten:
            return None
        anteil, n, (a, b) = max(kandidaten)
        return dict(namen=[namen.get(a, "?"), namen.get(b, "?")], prozent=round(anteil * 100), bilder=n) if anteil else None

    def _marke(self):
        """Alle 20 s die Datei diaschau-aktiv erneuern, solange Warteraum, Countdown oder Show laufen.
        Andere Dienste auf dem Rechner können daran rechenintensive Arbeit anhalten."""
        if self.modus not in ("lobby", "countdown", "show"):
            return
        if time.monotonic() - getattr(self, "_marke_zeit", 0) < 20:
            return
        self._marke_zeit = time.monotonic()
        try:
            (self.bewertungen.db.parent / "diaschau-aktiv").touch()
        except OSError as e:
            print("Diaschau-Marke:", e, flush=True)

    async def takt(self):
        while True:
            await asyncio.sleep(0.25)
            try:
                self._marke()
                jetzt = time.monotonic()
                if self.modus == "countdown" and jetzt >= self.countdown_bis:
                    self.modus, self.abend, self.ende = "show", {}, None
                    self.punkte, self.wertung, self.einig, self.gemeinsam = {}, {}, {}, {}
                    self.quiz, self.quizpunkte, self.seit_quiz = None, {}, 0
                    self.gezeigt_quelle, self.serien_herzen = {}, {}
                    self.abend_alt, self.gezeigt_vorher = [], 0
                    self.markiert_abend, self.duell_wuensche = {}, {}
                    k = self.start_bei
                    if k:   # beim Fortsetzen den Ordnertitel noch einmal einblenden
                        self.show[k] = dict(self.show[k], titel=self.bestand._titel(self.show[k]["ordner"]))
                    self._zeigen(k)
                    await self.senden()
                    continue
                if self.modus == "auswahl" and jetzt - getattr(self, "_auswahl_takt", 0) > 6:
                    # Katalog liest noch: neue Ordner und den Fortschritt laufend an Fernseher und Handys schicken
                    self._auswahl_takt = jetzt
                    k = self.bestand.katalog
                    if k.geaendert > self.bestand.geladen:
                        await asyncio.get_running_loop().run_in_executor(None, self.bestand.laden, True)
                        await self.senden()
                    elif k.stand["phase"] != "fertig":
                        await self.senden()
                if self.modus != "show" or self.angehalten_von:
                    continue
                if self.zoomer:                         # jemand schaut genauer hin: Bild bleibt stehen
                    self.zoomer = {c: t for c, t in self.zoomer.items() if jetzt - t < ZOOM_MAX}
                    if self.zoomer:
                        self.frist = max(self.frist, jetzt + 2)
                        continue
                    await self.senden()
                if self.quiz:
                    q = self.quiz
                    if not q["aufgedeckt"]:
                        anwesend = self._anwesend()
                        alle = anwesend and anwesend <= set(q["antworten"])
                        if (alle and jetzt - q["letzte"] >= NACH_ALLEN) or jetzt >= self.frist:
                            self._quiz_aufdecken()
                            await self.senden()
                    elif jetzt >= self.frist:
                        self._quiz_ende()
                        await self.senden()
                    continue
                if self.serie:
                    sr = self.serie
                    if sr["phase"] == "wahl":
                        anwesend = self._anwesend()
                        if (anwesend and anwesend <= sr["fertig"]) or jetzt >= self.frist:
                            self._serie_auswerten()
                            await self.senden()
                    elif jetzt >= self.frist:
                        if sr["ergebnis"]["offen"]:
                            self._serie_entscheiden("behalten", "Serien-Duell")
                        self.weiter()
                        await self.senden()
                    continue
                if self.i in self.wertung and self.spielmodus == "geschmack":   # aufgedeckt: kurz stehen lassen
                    if jetzt >= self.frist:
                        self.weiter()
                        await self.senden()
                    continue
                anwesend = self._anwesend()
                d = self.show[self.i]
                alle = anwesend and anwesend <= set(self.stimmen)
                if d["art"] == "video":
                    fertig = alle and all(self.stimmen[c] < 0 for c in anwesend)
                else:
                    fertig = alle and jetzt - self.letzte_stimme >= NACH_ALLEN
                if fertig or jetzt >= self.frist:
                    if not await self._aufdecken():
                        self.weiter()
                    await self.senden()
            except Exception as e:  # der Takt darf nie sterben
                print("Diaschau-Takt:", e, flush=True)

    # ---------- Nachlese: am Tag danach in Ruhe Löschwünsche, Markierungen und Aussortiertes durchgehen ----------
    NACHLESE_PERSON = "Nachlese"

    def _nachlese_bild(self, sha: str, pfad: str) -> dict:
        d = self.bestand.finden(sha)
        name = pfad.rsplit("/", 1)[-1]
        b = dict(sha=sha, pfad=pfad, name=name, ordner=pfad.rsplit("/", 1)[0] if "/" in pfad else "",
                 id=None, art="bild", aufnahme=None, datum="", quelle="", klein=None, gross=None, video=None,
                 drehung=0, gamma=1.0)
        if d:
            grad = self.medien.drehung.get(sha, 0) if d["art"] == "bild" else 0
            g = round(self.medien.gamma.get(sha, 1.0), 2) if d["art"] == "bild" else 1.0
            stand = f"d={grad}&g={g}"
            b.update(id=d["id"], art=d["art"], aufnahme=d["aufnahme"], datum=_datum_text(d["aufnahme"]),
                     quelle=d["quelle"], pfad=d["pfad"], name=d["pfad"].rsplit("/", 1)[-1], ordner=d["ordner"],
                     drehung=grad, gamma=g)
            if d["art"] == "video":
                b.update(klein=f"/poster/{d['id']}.jpg", gross=f"/poster/{d['id']}.jpg", video=f"/video/{d['id']}.mp4")
            else:
                b.update(klein=f"/klein/{d['id']}.jpg?{stand}" if (grad or g != 1.0 or sha not in self.bestand.kennung_id)
                         else f"/vorschau/{sha}.jpg", gross=f"/bild/{d['id']}.jpg?{stand}")
        return b

    def _noch_am_ort(self, sha: str) -> bool:
        """Aussortiert, aber noch nicht vom Schreibschritt verschoben (dann lässt es sich einfach zurückholen)."""
        d = self.bestand.finden(sha)
        return bool(d) and f"/{REST}/" not in f"/{d['pfad']}" and "#recycle" not in d["pfad"]

    def nachlese(self) -> dict:
        """Alles, was die Nachlese-Seite braucht: je Bild Stimmen (mit Namen und Zeit), Markierung, Notiz,
        Aussortierung, abgelehnte Löschwünsche. Sortieren und Filtern macht die Seite."""
        roh = self.bewertungen.nachlese_rohdaten()
        bilder: dict[str, dict] = {}

        def bild(sha, pfad):
            if sha not in bilder:
                bilder[sha] = dict(self._nachlese_bild(sha, pfad), stimmen=[], markiert=None, notiz=None,
                                   aussortiert=None, behalten=roh["behalten"].get(sha))
            return bilder[sha]
        for sha, person, wert, zeit, pfad in roh["stimmen"]:
            bild(sha, pfad)["stimmen"].append(dict(person=person, wert=wert, zeit=zeit))
        for sha, person, zeit, pfad in roh["markiert"]:
            bild(sha, pfad)["markiert"] = dict(person=person, zeit=zeit)
        for sha, text, person, zeit, pfad in roh["notizen"]:
            bild(sha, pfad)["notiz"] = dict(text=text, person=person, zeit=zeit)
        for sha, person, zeit, pfad, ziel in roh["aussortiert"]:
            bild(sha, pfad)["aussortiert"] = dict(person=person, zeit=zeit, ziel=ziel or "rest",
                                                  vorhanden=self._noch_am_ort(sha))
        return dict(bilder=list(bilder.values()), adresse=self.adresse)

    async def nachlese_aktion(self, m: dict) -> dict:
        sha = str(m.get("sha", ""))
        if not re.fullmatch(r"[0-9a-z]{16,80}", sha):
            return dict(ok=False, fehler="sha")
        d = self.bestand.finden(sha)
        pfad = d["pfad"] if d else str(m.get("pfad", ""))[:1000]
        wer, aktion = self.NACHLESE_PERSON, m.get("aktion")
        if aktion in ("loeschen", "rest"):
            # wie bisher: nichts wird sofort gelöscht; der Schreibschritt verschiebt später in Papierkorb bzw. „~ Rest“
            self.bewertungen.aussortieren(sha, wer, pfad, "papierkorb" if aktion == "loeschen" else "rest")
            self.bestand.weg_aendern(sha, True)
        elif aktion == "zurueckholen":
            self.bewertungen.zuruecknehmen(sha)
            self.bestand.weg_aendern(sha, False)
        elif aktion == "behalten":
            self.bewertungen.behalten(sha, wer, pfad, an=bool(m.get("an", True)))
        elif aktion == "markieren":
            an = bool(m.get("an"))
            (self.markiert.add if an else self.markiert.discard)(sha)
            self.bewertungen.markieren(sha, an, wer, pfad)
        elif aktion == "notiz":
            text = " ".join(str(m.get("text", "")).split())[:300]
            if text:
                self.notizen[sha] = text
            else:
                self.notizen.pop(sha, None)
            self.bewertungen.notieren(sha, text, wer, pfad)
            if self.rueckschreiber:
                self.rueckschreiber.anstossen()
        elif aktion == "drehen" and d and d["art"] == "bild":
            grad = (self.medien.drehung.get(sha, 0) + (90 if int(m.get("richtung", 1)) > 0 else -90)) % 360
            self.medien.drehung[sha] = grad
            self.bewertungen.drehen(sha, grad, wer, pfad)
        elif aktion == "hell" and d and d["art"] == "bild":
            g = round(max(0.3, min(3.0, float(m.get("gamma", 1)))), 2)
            g = 1.0 if abs(g - 1) <= 0.03 else g
            self.medien.gamma[sha] = g
            self.bewertungen.hell(sha, g, wer, pfad)
        else:
            return dict(ok=False, fehler="aktion")
        await self.senden()
        return dict(ok=True, bild=self._nachlese_bild(sha, pfad))

    async def nachricht(self, ws, info: dict, m: dict):
        typ = m.get("typ")
        if typ in self.NUR_LEITER and (not info.get("kennung") or info.get("kennung") != self._leiter()):
            return
        if self.quiz and typ in ("stimme", "drehen", "helligkeit", "helligkeit_vorschau", "aussortieren", "spulen",
                                 "video_start", "video_ende"):
            return                              # während des Quiz gilt nur das Raten
        if self.quiz and typ in ("zurueck", "anfang"):
            self.quiz = None                    # Quiz abbrechen, dann normal springen
        if typ == "quiz" and self.modus == "show" and not self.quiz:
            if self._quiz_starten(danach=self.i + 1 if self.i in self.wertung else self.i):
                await self.senden()
            return
        if typ == "update_pruefen":
            self.update_pruefen = bool(m.get("an"))
            self.bewertungen.einstellen(dict(update_pruefen=self.update_pruefen))
            if self.aussen:
                self.aussen.pruefen = self.update_pruefen
                if self.update_pruefen:
                    self.aussen.update_zeit = 0      # gleich einmal nachsehen
                    self.aussen.geaendert.set()
            await self.senden()
            return
        if typ == "feedback" and self.aussen and self._name(info.get("kennung")):
            from .aussen import technik
            t = technik(len(self.bestand.dateien), str(m.get("browser", ""))) if m.get("technik") else None
            ok = self.aussen.melden(self._name(info["kennung"]), str(m.get("art", "")), str(m.get("text", "")),
                                    str(m.get("mail", "")), t)
            await ws.send_str(json.dumps(dict(typ="feedback_antwort", ok=bool(ok))))
            await self.senden()
            return
        if typ == "antwort" and self.quiz and not self.quiz["aufgedeckt"] and self._name(info.get("kennung")):
            try:
                jahr = int(m.get("jahr"))
            except (TypeError, ValueError):
                return
            if self.quiz["von"] <= jahr <= self.quiz["bis"]:
                self.quiz["antworten"][info["kennung"]] = jahr
                self.quiz["letzte"] = time.monotonic()
                await self.senden()
            return
        if self.serie and not self.quiz and typ in ("stimme", "drehen", "helligkeit", "helligkeit_vorschau",
                                                    "aussortieren", "spulen", "notiz"):
            return                              # bei einer Serie gelten die Serien-Stimmen
        if typ == "zoom" and self.modus == "show" and self._name(info.get("kennung")):
            if m.get("an"):
                self.zoomer.setdefault(info["kennung"], time.monotonic())
            else:
                self.zoomer.pop(info["kennung"], None)
            await self.senden()
            return
        if typ == "serie_stimme" and self.serie and self.serie["phase"] == "wahl" and self._name(info.get("kennung")):
            mitglieder = {m["sha"]: m for m in self.show[self.serie["k"]]["mitglieder"]}
            sha, wert = str(m.get("sha", "")), int(m.get("wert", 0))
            if sha in mitglieder and wert in (-1, 0, 2):
                st = self.serie["stimmen"].setdefault(info["kennung"], {})
                if wert:
                    st[sha] = wert
                else:
                    st.pop(sha, None)
                self._duell_wunsch(mitglieder[sha], self._name(info["kennung"]), wert == -1)
                if wert != -1:   # „weg“ speichert _duell_wunsch als Löschwunsch (−2)
                    self.bewertungen.setzen(sha, self._name(info["kennung"]), wert,
                                            self.bestand.dateien[mitglieder[sha]["id"]]["pfad"])
                await self.senden()
            return
        if typ == "serie_fertig" and self.serie and self.serie["phase"] == "wahl" and self._name(info.get("kennung")):
            (self.serie["fertig"].add if m.get("fertig", True) else self.serie["fertig"].discard)(info["kennung"])
            await self.senden()
            return
        if typ == "serie_einzeln" and self.serie and self.modus == "show":
            self._serie_einzeln()
            await self.senden()
            return
        if typ == "serie_entscheidung" and self.serie:
            self._serie_entscheiden(str(m.get("wahl")), self._name(info.get("kennung")) or "Spielleiter")
            await self.senden()
            return
        if self.serie and not self.quiz and typ == "weiter" and self.modus == "show" and int(m.get("schritt", 1)) == 1:
            if self.serie["phase"] == "wahl":
                self._serie_auswerten()
            else:
                if self.serie["ergebnis"]["offen"]:
                    self._serie_entscheiden("behalten", self._name(info.get("kennung")) or "Spielleiter")
                self.weiter()
            await self.senden()
            return
        if self.quiz and typ == "weiter" and self.modus == "show":
            if self.quiz["aufgedeckt"]:
                self._quiz_ende()
            else:
                self._quiz_aufdecken()
            await self.senden()
            return
        if typ == "hallo":
            info["rolle"] = m.get("rolle", "handy")
            info["seite"] = m.get("seite")              # Version der geladenen Seite; fehlt bei ganz alten Seiten
            if info["rolle"] == "tv":
                print("Diaschau: Fernseher verbunden,", info["seite"] or "alte Seite ohne Version",
                      info.get("agent", ""), flush=True)
            info["kennung"] = m.get("kennung") or None
        elif typ == "name":
            name = str(m.get("name", "")).strip()[:20]
            if not name:
                return
            kennung = info.get("kennung") or m.get("kennung") or uuid.uuid4().hex
            info["kennung"] = kennung
            t = next((t for t in self.teilnehmer if t["kennung"] == kennung), None)
            if t:
                t["name"] = name
            else:
                self.teilnehmer.append(dict(kennung=kennung, name=name))
        elif typ == "ordner" and self.modus == "auswahl":
            self.ordner, self.fokus = str(m.get("pfad", "")), None
            self.bestand.katalog.vorziehen(self.ordner)   # diesen Ordner zuerst auflisten und lesen
            self._auswahl_takt = time.monotonic() - 5    # in ~3 s neu laden und schicken
        elif typ == "fokus" and self.modus == "auswahl":
            self.fokus = m.get("pfad")
        elif typ == "waehlen" and self.modus == "auswahl":
            self.waehlen(str(m.get("pfad") or self.ordner))
        elif typ == "start" and self.modus == "lobby" and self.bestand.katalog.geaendert > self.bestand.geladen:
            self.bestand.laden(erzwingen=True)    # inzwischen gelesene Dateien noch mitnehmen
            self.waehlen(self.show_pfad)
            self.start_bei = self.fortsetzung if m.get("fortsetzen") and self.fortsetzung else 0
            self.modus, self.countdown_bis = "countdown", time.monotonic() + 3.5
        elif typ == "start" and self.modus == "lobby" and self.show:
            self.start_bei = self.fortsetzung if m.get("fortsetzen") and self.fortsetzung else 0
            self.modus, self.countdown_bis = "countdown", time.monotonic() + 3.5
        elif typ == "beenden" and self.modus == "show" and self.angehalten_von and self._name(info.get("kennung")):
            self._beenden(abgebrochen=True)
        elif typ in ("stopp", "auswahl"):
            self.modus, self.angehalten_von = "auswahl", None
            if self.show_pfad:
                self.ordner, self.fokus = self.show_pfad.rsplit("/", 1)[0], self.show_pfad
        elif self.modus == "show" and typ == "stimme" and self._name(info.get("kennung")):
            wert = int(m.get("wert", 0))
            if wert not in (-2, -1, 0, 1, 2):      # -2 = Löschvorschlag (löschen darf nur der Spielleiter)
                return
            c = info["kennung"]
            verdeckt = self.spielmodus == "geschmack"
            if verdeckt and self.i in self.wertung:      # schon aufgedeckt: Stimme steht fest
                return
            vorher = self.stimmen.get(c, 0)
            if wert and wert != vorher and not self.anonym and not verdeckt:
                await self.ereignis(dict(typ="stimme", name=self._name(c), wert=wert))
            if wert:
                self.stimmen[c] = wert
                self.stimmzeit[c] = time.monotonic()
            else:
                self.stimmen.pop(c, None)
                self.stimmzeit.pop(c, None)
            self.abend[self.i] = dict(self.stimmen)
            self.letzte_stimme = time.monotonic()
            d = self.show[self.i]
            self.bewertungen.setzen(d["sha"], self._name(c), wert, self.bestand.dateien[d["id"]]["pfad"])
        elif self.modus == "show" and typ == "halten" and self._name(info.get("kennung")):
            if self.angehalten_von:
                self.angehalten_von = None
                self.frist = time.monotonic() + max(self.rest, 3)
            else:
                self.angehalten_von = self._name(info.get("kennung")) or "Jemand"
                self.rest = max(0.0, self.frist - time.monotonic())
        elif self.modus == "show" and typ == "drehen" and self.show[self.i]["art"] == "bild":
            d = self.show[self.i]
            grad = (self.medien.drehung.get(d["sha"], 0) + (90 if int(m.get("richtung", 1)) > 0 else -90)) % 360
            self.medien.drehung[d["sha"]] = grad
            self.bewertungen.drehen(d["sha"], grad, self._name(info["kennung"]), self.bestand.dateien[d["id"]]["pfad"])
            self.medien.vorbereiten([d["id"]])
            if not self.angehalten_von:   # etwas Zeit geben, das gedrehte Bild anzusehen
                self.frist = max(self.frist, time.monotonic() + 4)
        elif self.modus == "show" and typ == "helligkeit_vorschau" and self.show[self.i]["art"] == "bild":
            await self.ereignis(dict(typ="helligkeit", gamma=max(0.3, min(3.0, float(m.get("gamma", 1)))),
                                     id=self.show[self.i]["id"]))
            return
        elif self.modus == "show" and typ == "helligkeit" and self.show[self.i]["art"] == "bild":
            d = self.show[self.i]
            g = round(max(0.3, min(3.0, float(m.get("gamma", 1)))), 2)
            if abs(g - 1) <= 0.03:
                g = 1.0
            self.medien.gamma[d["sha"]] = g
            self.bewertungen.hell(d["sha"], g, self._name(info["kennung"]), self.bestand.dateien[d["id"]]["pfad"])
            self.medien.vorbereiten([d["id"]])
            if not self.angehalten_von:
                self.frist = max(self.frist, time.monotonic() + 4)
        elif typ == "notiz" and re.fullmatch(r"[0-9a-z]{16,80}", str(m.get("sha", ""))):
            sha = m["sha"]
            i = self.bestand.kennung_id.get(sha)
            if i is None:
                return
            text = " ".join(str(m.get("text", "")).split())[:300]
            if text:
                self.notizen[sha] = text
            else:
                self.notizen.pop(sha, None)
            self.bewertungen.notieren(sha, text, self._name(info["kennung"]), self.bestand.dateien[i]["pfad"])
            if self.rueckschreiber:
                self.rueckschreiber.anstossen()
        elif typ == "markieren" and self.modus == "show" and not self.quiz and not self.serie \
                and self.show[self.i]["art"] in ("bild", "video"):
            d = self.show[self.i]
            an = d["sha"] not in self.markiert
            (self.markiert.add if an else self.markiert.discard)(d["sha"])
            self.bewertungen.markieren(d["sha"], an, self._name(info["kennung"]), self.bestand.dateien[d["id"]]["pfad"])
            if an:
                self.markiert_abend[d["sha"]] = self._item(self.i)
                if not self.angehalten_von:   # kurz stehen lassen, damit man das Abzeichen sieht
                    self.frist = max(self.frist, time.monotonic() + 3)
        elif typ == "markieren" and self.modus == "ende" and self.ende:
            v = next((v for v in self.ende.get("markiert", []) if v["sha"] == m.get("sha")), None)
            if v:   # in der Liste am Ende: Markierung aufheben bzw. wieder setzen
                an = not v.get("an", True) if "an" not in m else bool(m["an"])
                v["an"] = an
                (self.markiert.add if an else self.markiert.discard)(v["sha"])
                self.bewertungen.markieren(v["sha"], an, self._name(info["kennung"]), self.bestand.dateien[v["id"]]["pfad"])
        elif self.modus == "ende" and typ == "aussortieren" and self.ende:
            v = next((v for v in self.ende.get("vorschlaege", []) if v["sha"] == m.get("sha")), None)
            if v:
                if m.get("behalten"):
                    v["behalten"] = True
                else:
                    self.bewertungen.aussortieren(v["sha"], self._name(info["kennung"]), self.bestand.dateien[v["id"]]["pfad"])
                    self.bestand.weg_aendern(v["sha"], True)
                    v["weg"] = True
        elif self.modus == "show" and typ == "aussortieren":
            d = self.show[self.i]
            self.bewertungen.aussortieren(d["sha"], self._name(info["kennung"]), self.bestand.dateien[d["id"]]["pfad"])
            self.bestand.weg_aendern(d["sha"], True)
            await self.ereignis(dict(typ="aussortiert"))
            self.weiter(1)
        elif typ == "zuruecknehmen" and re.fullmatch(r"[0-9a-z]{16,80}", str(m.get("sha", ""))):
            self.bewertungen.zuruecknehmen(m["sha"])
            self.bestand.weg_aendern(m["sha"], False)
        elif self.modus == "show" and typ == "spulen" and self.show[self.i]["art"] == "video":
            sek = max(-60, min(60, int(m.get("sekunden", 0))))
            if sek < 0:
                self.frist += -sek          # zurückspulen verlängert die Sicherheitsfrist
            await self.ereignis(dict(typ="spulen", sekunden=sek, id=self.show[self.i]["id"]))
            return
        elif self.modus == "show" and typ == "weiter":
            schritt = max(1, min(100, int(m.get("schritt", 1))))
            if schritt == 1 and await self._aufdecken():   # Spielmodus: erst aufdecken, ein zweites Tippen springt
                self.angehalten_von = None
            else:
                self.weiter(schritt)
        elif self.modus == "show" and typ == "zurueck":
            self.weiter(-max(1, min(100, int(m.get("schritt", 1)))))
        elif self.modus == "show" and typ == "anfang":
            self._zeigen(0)
        elif self.modus == "show" and typ == "video_start" and m.get("id") == self.show[self.i]["id"]:
            d = self.show[self.i]
            if not self.angehalten_von:
                self.frist = time.monotonic() + (d["dauer"] or VIDEO_UNBEKANNT) + 3
            return
        elif self.modus == "show" and typ == "video_ende" and m.get("id") == self.show[self.i]["id"]:
            if not self.angehalten_von and not await self._aufdecken():
                self.weiter()
        elif typ == "spielmodus" and self.modus == "lobby" and m.get("modus") in SPIELMODI:
            self.spielmodus = m["modus"]
            self.bewertungen.einstellen(dict(spielmodus=self.spielmodus))
        elif typ == "dauer":
            self.dauer = max(3, min(30, int(m.get("sekunden", self.dauer))))
            self.bewertungen.einstellen(dict(dauer=self.dauer))
        elif typ == "einstellungen":
            if "dauer" in m:
                neu = max(3, min(30, int(m["dauer"])))
                if self.modus == "show":   # laufendes Bild an die neue Dauer anpassen
                    self.frist += neu - self.dauer
                    self.rest = max(0.0, self.rest + neu - self.dauer)
                self.dauer = neu
            if "spielzeit" in m:
                self.spielzeit = max(15, min(120, int(m["spielzeit"])))
            if "kenburns" in m and float(m["kenburns"]) in self.KENBURNS:
                self.kenburns = float(m["kenburns"])
            if "anonym" in m:
                self.anonym = bool(m["anonym"])
            if "weiterlaufen" in m:
                self.weiterlaufen = bool(m["weiterlaufen"])
            if "notizen_zeigen" in m:
                self.notizen_zeigen = bool(m["notizen_zeigen"])
            if "quiz_alle" in m and int(m["quiz_alle"]) in QUIZ_ALLE:
                self.quiz_alle = int(m["quiz_alle"])
            if m.get("serie_ohne_herz") in SERIE_OHNE_HERZ:
                self.serie_ohne_herz = m["serie_ohne_herz"]
            if m.get("sprache_tv") in SPRACHEN:
                self.sprache_tv = m["sprache_tv"]
            self.bewertungen.einstellen(dict(dauer=self.dauer, spielzeit=self.spielzeit, kenburns=self.kenburns, anonym=self.anonym,
                                             weiterlaufen=self.weiterlaufen, notizen_zeigen=self.notizen_zeigen,
                                             quiz_alle=self.quiz_alle, serie_ohne_herz=self.serie_ohne_herz,
                                             sprache_tv=self.sprache_tv))
        else:
            return
        await self.senden()


# ---------------------------------------------------------------- Webserver
def _adresse(port: int) -> str:
    if os.environ.get("PV_ADRESSE"):
        return os.environ["PV_ADRESSE"]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 80))
            ip = s.getsockname()[0]
    except OSError:
        ip = socket.gethostname()
    return f"http://{ip}/" if port == 80 else f"http://{ip}:{port}/"


def starten(daten: Path, quellen: Path, wurzeln: list[str]):
    port = int(os.environ.get("PV_PORT", 8080))
    app, _ = bauen(daten, quellen, wurzeln, port)
    web.run_app(app, port=port, print=None)


def bauen(daten: Path, quellen: Path, wurzeln: list[str], port: int):
    """Alles aufbauen und die Web-Anwendung zurückgeben (Docker: starten(); Laptop-Fassung: eigener Runner)."""
    katalog = Katalog(daten, quellen, wurzeln)
    katalog.starten()
    analyse = Analyse(Path(os.environ["PV_ANALYSE"]) if os.environ.get("PV_ANALYSE") else None)
    print("Fotoanalyse:", "angebunden" if analyse.aktiv else "nicht angebunden", flush=True)
    bestand = Bestand(daten, quellen, wurzeln, katalog, analyse)
    bewertungen = Bewertungen(daten)
    bestand.weg = bewertungen.aussortierte()
    bestand.laden(erzwingen=True)
    medien = Medien(daten, quellen, bestand)
    raum = Raum(bestand, medien, bewertungen, _adresse(port))
    from .zurueckschreiben import Rueckschreiber, baustein
    app = baustein()
    if app:
        raum.rueckschreiber = Rueckschreiber(daten, app)
        raum.rueckschreiber.starten()
    print("Notizen zurückschreiben:", app.name if app else "aus", flush=True)
    from .aussen import Aussen, UPDATE_URL, FEEDBACK_URL
    aussen = Aussen(daten, os.environ.get("PV_UPDATE_URL") or UPDATE_URL,
                    os.environ.get("PV_FEEDBACK_URL") or FEEDBACK_URL)
    aussen.pruefen = raum.update_pruefen
    aussen.bei_aenderung = raum.senden
    raum.aussen = aussen
    print(f"Photovoting {__version__}; Update-Prüfung:",
          {None: "noch nicht gefragt", True: "an", False: "aus"}[raum.update_pruefen],
          "| Feedback an:", aussen.feedback_url or "(kein Empfangsdienst, Meldungen bleiben im Postausgang)", flush=True)
    print(f"Diaschau: {len(bestand.dateien)} Dateien in {len(bestand.ordner)} Ordnern, "
          f"Fernseher: {raum.adresse}tv, Handys: {raum.adresse}", flush=True)

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        info = {"rolle": "handy", "kennung": None, "agent": request.headers.get("User-Agent", "")[:80],
                "ip": request.remote}
        raum.sockets[ws] = info
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        await raum.nachricht(ws, info, json.loads(msg.data))
                    except (ValueError, KeyError, TypeError) as e:
                        print("Diaschau-Nachricht:", e, flush=True)
        finally:
            raum.sockets.pop(ws, None)
            await raum.senden()
        return ws

    async def medium(request):
        id_ = int(request.match_info["id"])
        if bestand.datei(id_) is None:
            raise web.HTTPNotFound()
        try:
            pfad = await medien.holen(id_, poster=request.path.startswith("/poster/"))
        except Exception as e:
            print("Diaschau-Medium:", bestand.datei(id_)["pfad"], e, flush=True)
            raise web.HTTPNotFound()
        return web.FileResponse(pfad, headers={"Cache-Control": "max-age=86400"})

    async def vorschau(request):
        sha = request.match_info["sha"]
        if not re.fullmatch(r"[0-9a-z]{16,80}", sha):
            raise web.HTTPNotFound()
        id_ = bestand.kennung_id.get(sha)
        d = bestand.dateien.get(id_) if id_ else None
        p = medien.grund_klein(d, erzeugen=False) if d else None
        if p is None:
            mini = bestand.mini / f"{sha}.jpg"
            p = mini if mini.exists() else None
        if p is None and d:
            try:
                p = await asyncio.get_running_loop().run_in_executor(medien.pool, medien.grund_klein, d)
            except Exception:
                p = None
        if p is None:
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Cache-Control": "max-age=86400"})

    async def qr(request):
        import segno
        import io
        puffer = io.BytesIO()
        segno.make(raum.adresse, error="m").save(puffer, kind="svg", scale=8, border=2, dark="#000", light="#fff")
        svg = puffer.getvalue().decode()
        svg = re.sub(r'width="(\d+)" height="(\d+)"', r'viewBox="0 0 \1 \2"', svg, count=1)   # frei skalierbar
        return web.Response(text=svg, content_type="image/svg+xml")

    def seite(name):
        async def h(request):
            texte = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((HIER / "i18n").glob("*.json"))}
            text = ((HIER / name).read_text(encoding="utf-8").replace("__VERSION__", VERSION)
                    .replace("__TEXTE__", json.dumps(texte, ensure_ascii=False)))
            return web.Response(text=text, content_type="text/html", charset="utf-8",
                                headers={"Cache-Control": "no-store, max-age=0"})
        return h

    async def beim_start(app):
        app["takt"] = asyncio.ensure_future(raum.takt())
        app["aussen"] = asyncio.ensure_future(aussen.laufen())

    app = web.Application()
    app.router.add_get("/", seite("handy.html"))
    app.router.add_get("/nachlese", seite("nachlese.html"))

    async def nachlese_daten(request):
        return web.json_response(raum.nachlese(), headers={"Cache-Control": "no-store"})

    async def nachlese_aktion(request):
        if request.content_type != "application/json":      # nur von der eigenen Seite (fetch mit JSON)
            raise web.HTTPUnsupportedMediaType()
        try:
            m = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        return web.json_response(await raum.nachlese_aktion(m if isinstance(m, dict) else {}))
    app.router.add_get("/nachlese/daten", nachlese_daten)
    app.router.add_post("/nachlese/aktion", nachlese_aktion)
    app.router.add_get("/tv", seite("tv.html"))
    app.router.add_get("/ws", ws_handler)
    app.router.add_get(r"/bild/{id:\d+}.jpg", medium)
    app.router.add_get(r"/video/{id:\d+}.mp4", medium)
    app.router.add_get(r"/poster/{id:\d+}.jpg", medium)

    async def klein(request):
        id_ = int(request.match_info["id"])
        if bestand.datei(id_) is None:
            raise web.HTTPNotFound()
        try:
            p = await asyncio.get_running_loop().run_in_executor(medien.pool, medien.klein, bestand.datei(id_))
        except Exception:
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Cache-Control": "max-age=86400"})

    async def wach(request):
        p = await asyncio.get_running_loop().run_in_executor(medien.pool, medien.wach_video)
        return web.FileResponse(p, headers={"Cache-Control": "max-age=86400"})
    app.router.add_get(r"/klein/{id:\d+}.jpg", klein)
    app.router.add_get("/wach.mp4", wach)
    app.router.add_get(r"/vorschau/{sha}.jpg", vorschau)
    app.router.add_get("/qr.svg", qr)
    async def favicon(request):
        return web.FileResponse(HIER / "favicon.svg", headers={"Cache-Control": "max-age=86400"})
    app.router.add_get("/favicon.svg", favicon)
    app.router.add_get("/favicon.ico", favicon)
    app.on_startup.append(beim_start)
    return app, raum
