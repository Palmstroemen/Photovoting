"""Katalog: liest die Fotoordner selbst ein, ohne die Fotoanalyse.

Je Datei wird gespeichert: Pfad, Größe, Änderungszeit, Inhaltskennung, Art (bild/video), Aufnahmezeit (EXIF,
Video-Metadaten, Dateiname oder Dateidatum), Kamera, Bildgröße, Videodauer.

Inhaltskennung: blake2b über Dateigröße, die ersten 64 KB und die letzten 64 KB. Das liest nur gut 128 KB je
Datei (statt der ganzen Datei), übersteht aber Umbenennen und Verschieben. Bewertungen, Drehung usw. hängen an
dieser Kennung.

Miniatur: JPEGs von Kameras und Handys enthalten im EXIF-Kopf ein kleines Vorschaubild (meist 160 × 120). Das
steckt in den ohnehin gelesenen ersten 64 KB und wird, richtig gedreht, als Miniatur gespeichert, für Mosaike und
als erste Vorschau. Größere Vorschauen entstehen erst bei Bedarf (Medien in server.py).

Ablauf: Beim Start und dann regelmäßig werden alle Ordner nur aufgelistet (schnell, auch übers Netz), danach
werden neue oder geänderte Dateien im Hintergrund gelesen. Ordner, die gerade in der Show gebraucht werden, kommen
zuerst dran (vorziehen). Fehlen beim Auflisten mehr als 20 % der bekannten Dateien, wird nichts gelöscht
(Freigabe vermutlich nicht eingehängt).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

BILD = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp"}
VIDEO = {".mp4", ".mov", ".m4v", ".avi", ".mts", ".m2ts", ".3gp", ".mkv", ".mpg", ".mpeg", ".wmv", ".dv"}
AUSLASSEN = {"@eadir", "#recycle", "#snapshot", "@recycle", "@recently-snapshot", ".@__thumb", "$recycle.bin",
             ".thumbnails", "@sharebin"}
KOPF = 64 * 1024
T = Image.Transpose
DREHEN = {2: T.FLIP_LEFT_RIGHT, 3: T.ROTATE_180, 4: T.FLIP_TOP_BOTTOM, 5: T.TRANSPOSE, 6: T.ROTATE_270,
          7: T.TRANSVERSE, 8: T.ROTATE_90}
NAME_DATUM = re.compile(r"(?<!\d)(19[89]\d|20[0-4]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?([0-2]\d|3[01])"
                        r"(?:[-_. T]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?(?!\d)")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dateien (
    id        INTEGER PRIMARY KEY,
    pfad      TEXT UNIQUE NOT NULL,     -- relativ zum Quellordner, z. B. photo/Archiv/2025/…
    groesse   INTEGER,
    mtime     REAL,
    kennung   TEXT,                     -- Inhaltskennung (Größe + Anfang + Ende), NULL = noch nicht gelesen
    art       TEXT,                     -- bild | video
    aufnahme  TEXT,                     -- ISO-Zeit
    datum_quelle TEXT,                  -- exif | video | dateiname | dateidatum
    kamera    TEXT,
    breite    INTEGER,
    hoehe     INTEGER,
    dauer     REAL,
    miniatur  INTEGER DEFAULT 0,        -- 1 = eingebettete Miniatur gespeichert
    fehler    TEXT
);
CREATE INDEX IF NOT EXISTS dateien_kennung ON dateien(kennung);
"""


LESEN = 256 * 1024          # so viel vom Anfang lesen: reicht fast immer für EXIF, Miniatur und Bildgröße


def kennung_und_kopf(pfad: Path, groesse: int) -> tuple[str, bytes]:
    """Kennung = blake2b(Größe, erste 64 KB, letzte 64 KB). Gelesen werden 256 KB vom Anfang (für EXIF) und
    64 KB vom Ende – zwei Lesezugriffe, damit es auch über ein langsames Netz zügig geht."""
    with open(pfad, "rb", buffering=0) as f:
        kopf = f.read(min(LESEN, groesse))
        if groesse > 2 * KOPF:
            f.seek(-KOPF, os.SEEK_END)
            ende = f.read(KOPF)
        else:
            ende = b""
    h = hashlib.blake2b(digest_size=16)
    h.update(str(groesse).encode())
    h.update(kopf[:KOPF])
    h.update(ende)
    return h.hexdigest(), kopf


def _miniatur_aus_kopf(kopf: bytes) -> bytes | None:
    """Eingebettetes JPEG-Vorschaubild aus dem EXIF-Block (APP1) holen."""
    if not kopf.startswith(b"\xff\xd8"):
        return None
    i = 2
    while i + 4 < len(kopf) and kopf[i] == 0xFF:
        marke, laenge = kopf[i + 1], int.from_bytes(kopf[i + 2:i + 4], "big")
        if marke == 0xE1 and kopf[i + 4:i + 10] == b"Exif\x00\x00":
            block = kopf[i + 4:i + 2 + laenge]
            a = block.find(b"\xff\xd8", 10)
            if a > 0:
                e = block.find(b"\xff\xd9", a)
                if e > a:
                    return block[a:e + 2]
            return None
        if marke == 0xDA:      # Bilddaten beginnen
            return None
        i += 2 + laenge
    return None


def _exif_datum(exif) -> str | None:
    try:
        sub = exif.get_ifd(0x8769)
    except Exception:
        sub = {}
    for wert in (sub.get(0x9003), sub.get(0x9004), exif.get(0x0132)):
        if isinstance(wert, str):
            try:
                d = datetime.strptime(wert.strip()[:19], "%Y:%m:%d %H:%M:%S")
                if 1980 < d.year < 2100:
                    return d.isoformat()
            except ValueError:
                pass
    return None


def _name_datum(name: str) -> str | None:
    m = NAME_DATUM.search(name)
    if not m:
        return None
    try:
        teile = [int(x) if x else 0 for x in m.groups()]
        return datetime(*teile).isoformat()
    except ValueError:
        return None


class Katalog:
    def __init__(self, daten: Path, quellen: Path, wurzeln: list[str], ffprobe: str | None = None):
        self.db = daten / "photovoting.db"
        self.mini = daten / "cache" / "mini"
        self.mini.mkdir(parents=True, exist_ok=True)
        from . import programme
        self.quellen, self.wurzeln = quellen, wurzeln
        self.ffprobe = ffprobe or programme.ffprobe()        # None: Videos über ffmpeg lesen (Laptop-Fassung)
        self.ffmpeg = programme.ffmpeg()
        self._vorrang: list[str] = []         # zuerst lesen (Ordnerpfade, relativ wie in der Datenbank)
        self._vorrang_liste: list[str] = []   # zuerst auflisten
        self.ordner_zahl: dict[str, int] = {}  # beim Auflisten gefundene Fotos/Videos je Ordner (samt Unterordnern)
        self.ordner_offen: set[str] = set()     # schon entdeckt, Inhalt noch nicht aufgelistet
        self._wecker = threading.Event()
        self._lese_wecker = threading.Event()
        self.stand = dict(phase="startet", gelistet=0, offen=0, gelesen=0, fehler=0, zuletzt=None)
        self.geaendert = 0.0          # Zeitpunkt der letzten Änderung (für den Server: neu laden)
        from concurrent.futures import ThreadPoolExecutor
        self._pool = ThreadPoolExecutor(8)   # Netzzugriffe warten vor allem: parallel geht es viel schneller
        with self._con() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)

    def _con(self):
        return sqlite3.connect(self.db, timeout=60)

    # -- von außen
    def vorziehen(self, ordner: str):
        """Diesen Ordner (samt Unterordnern) als Nächstes lesen, z. B. weil er gleich gezeigt wird."""
        if not ordner:
            return
        self._vorrang.insert(0, ordner)
        self._vorrang_liste.insert(0, ordner)
        self._wecker.set()
        self._lese_wecker.set()

    def starten(self, pause_minuten: float = 30):
        threading.Thread(target=self._schleife, args=(pause_minuten,), daemon=True, name="katalog").start()

    # -- Ablauf
    def _leser(self):
        """Liest laufend, was das Auflisten einträgt – parallel, damit der Ordnerbaum nicht auf das Lesen wartet."""
        while True:
            self._lese_wecker.wait(5)
            self._lese_wecker.clear()
            try:
                self._lesen(zwischendurch=True)
            except Exception as e:
                print("Katalog (Lesen):", e, flush=True)

    def _offen(self) -> int:
        with self._con() as con:
            return con.execute("SELECT count(*) FROM dateien WHERE kennung IS NULL AND fehler IS NULL").fetchone()[0]

    def _schleife(self, pause_minuten: float):
        threading.Thread(target=self._leser, daemon=True, name="katalog-lesen").start()
        while True:
            try:
                self._auflisten()
                self.stand["phase"] = "liest Dateien"
                self._lese_wecker.set()
                while self._offen():
                    time.sleep(2)
                self.stand["phase"] = "fertig"
            except Exception as e:      # nie sterben; beim nächsten Durchgang neu versuchen
                self.stand["phase"] = f"Fehler: {e}"
                print("Katalog:", e, flush=True)
            self._wecker.wait(pause_minuten * 60)
            self._wecker.clear()

    def _rel(self, pfad) -> str:
        return os.path.relpath(pfad, self.quellen).replace(os.sep, "/")

    def _naechster_ordner(self, schlange):
        """Breite zuerst (Eltern vor Kindern); ein gerade geöffneter Ordner springt vor."""
        while self._vorrang_liste:
            v = self._vorrang_liste[0]
            for i, (rel, _) in enumerate(schlange):
                if rel == v or rel.startswith(v + "/"):
                    eintrag = schlange[i]
                    del schlange[i]
                    return eintrag
            self._vorrang_liste.pop(0)          # nichts mehr offen darunter
        return schlange.popleft()

    def _dateien_auf_platte(self):
        from collections import deque
        self.ordner_zahl, self.ordner_offen = {}, set()
        schlange = deque()
        for w in self.wurzeln:
            schlange.append((w, self.quellen / w))
            self.ordner_offen.add(w)
        while schlange:
            rel, ordner = self._naechster_ordner(schlange)
            try:
                eintraege = list(os.scandir(ordner))
            except OSError:
                eintraege = []
            unterordner = []
            for e in eintraege:
                name = e.name
                if name.startswith(".") or name.lower() in AUSLASSEN:
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not name.startswith(("#", "@", "$")):
                            unterordner.append(e)
                        continue
                    endung = os.path.splitext(name)[1].lower()
                    if endung not in BILD and endung not in VIDEO:
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                teile = [] if "~ Rest" in rel.split("/") else rel.split("/")   # Aussortiertes zählt nicht mit
                for k in range(1, len(teile) + 1):
                    p = "/".join(teile[:k])
                    self.ordner_zahl[p] = self.ordner_zahl.get(p, 0) + 1
                yield f"{rel}/{name}", st.st_size, st.st_mtime
            # Jahres-/Datumsordner absteigend (2026 vor 2025 …), danach Themenordner wie „Natur“ alphabetisch
            datum = sorted((u for u in unterordner if u.name[:1].isdigit()), key=lambda u: u.name.lower(), reverse=True)
            andere = sorted((u for u in unterordner if not u.name[:1].isdigit()), key=lambda u: u.name.lower())
            for u in datum + andere:
                r = f"{rel}/{u.name}"
                self.ordner_offen.add(r)
                self.ordner_zahl.setdefault(r, 0)
                schlange.append((r, Path(u.path)))
            self.ordner_offen.discard(rel)

    def _auflisten(self):
        """Ordner durchgehen und laufend eintragen: alle paar Sekunden die neuen Dateien in den Katalog schreiben und
        gleich lesen. So erscheinen die ersten Ordner nach Sekunden, nicht erst nach dem ganzen (Netz-)Laufwerk."""
        self.stand["phase"] = "listet Ordner auf"
        self.stand["gelistet"] = 0
        with self._con() as con:
            bekannt = {p: (g, m) for p, g, m in con.execute("SELECT pfad, groesse, mtime FROM dateien")}
        platte, neu, geaendert = {}, [], []
        zeit = time.monotonic()
        zahl_neu = zahl_geaendert = 0

        def eintragen():
            nonlocal neu, geaendert, zeit, zahl_neu, zahl_geaendert
            if neu or geaendert:
                with self._con() as con:
                    con.executemany("INSERT OR IGNORE INTO dateien (pfad, groesse, mtime) VALUES (?,?,?)", neu)
                    con.executemany("UPDATE dateien SET groesse=?, mtime=?, kennung=NULL, fehler=NULL WHERE pfad=?",
                                    geaendert)
                zahl_neu += len(neu)
                zahl_geaendert += len(geaendert)
                neu, geaendert = [], []
                self._lese_wecker.set()
            zeit = time.monotonic()

        for pfad, groesse, mtime in self._dateien_auf_platte():
            platte[pfad] = (groesse, mtime)
            alt = bekannt.get(pfad)
            if alt is None:
                neu.append((pfad, groesse, mtime))
            elif alt != (groesse, mtime):
                geaendert.append((groesse, mtime, pfad))
            self.stand["gelistet"] = len(platte)
            if len(neu) + len(geaendert) >= 400 or (neu or geaendert) and time.monotonic() - zeit > 3:
                eintragen()
        eintragen()
        fehlt = [p for p in bekannt if p not in platte]
        if bekannt and len(fehlt) > 0.2 * len(bekannt):
            print(f"Katalog: {len(fehlt)} von {len(bekannt)} Dateien fehlen – Freigabe nicht eingehängt? "
                  f"Es wird nichts gelöscht.", flush=True)
        elif fehlt:
            with self._con() as con:
                con.executemany("DELETE FROM dateien WHERE pfad = ?", [(p,) for p in fehlt])
            self.geaendert = time.time()
        print(f"Katalog: {len(platte)} Dateien, {zahl_neu} neu, {zahl_geaendert} geändert, "
              f"{len(fehlt)} verschwunden", flush=True)

    def _naechste(self, con, n=48) -> list[tuple]:
        while self._vorrang:
            o = self._vorrang[0]
            reihe = con.execute("SELECT id, pfad, groesse, mtime FROM dateien WHERE kennung IS NULL AND fehler IS NULL "
                                "AND (pfad LIKE ? ) LIMIT ?", (o + "/%", n)).fetchall()
            if reihe:
                return reihe
            self._vorrang.pop(0)
        return con.execute("SELECT id, pfad, groesse, mtime FROM dateien WHERE kennung IS NULL AND fehler IS NULL "
                           "ORDER BY pfad LIMIT ?", (n,)).fetchall()

    def _lesen(self, zwischendurch: bool = False):
        if not zwischendurch:
            self.stand["phase"] = "liest Dateien"
        con = self._con()
        try:
            self.stand["offen"] = con.execute(
                "SELECT count(*) FROM dateien WHERE kennung IS NULL AND fehler IS NULL").fetchone()[0]
            while True:
                reihe = self._naechste(con)
                if not reihe:
                    break
                # erst alles lesen (ohne Sperre), dann in einem kurzen Zug schreiben: so wartet die Show nie lange
                ergebnisse = list(self._pool.map(self._sicher_lesen, reihe))
                for (id_, pfad, groesse, mtime), (werte, fehler) in zip(reihe, ergebnisse):
                    try:
                        if fehler:
                            raise fehler
                        con.execute("UPDATE dateien SET kennung=:kennung, art=:art, aufnahme=:aufnahme, "
                                    "datum_quelle=:datum_quelle, kamera=:kamera, breite=:breite, hoehe=:hoehe, "
                                    "dauer=:dauer, miniatur=:miniatur WHERE id=:id", dict(werte, id=id_))
                        self.stand["gelesen"] += 1
                    except Exception as e:
                        con.execute("UPDATE dateien SET fehler=? WHERE id=?", (str(e)[:200], id_))
                        self.stand["fehler"] += 1
                    self.stand["offen"] = max(0, self.stand["offen"] - 1)
                    self.stand["zuletzt"] = pfad
                con.commit()
                self.geaendert = time.time()
        finally:
            con.close()

    def _sicher_lesen(self, zeile):
        _, pfad, groesse, mtime = zeile
        try:
            return self._datei_lesen(pfad, groesse, mtime), None
        except Exception as e:
            return None, e

    def _datei_lesen(self, pfad: str, groesse: int, mtime: float) -> dict:
        voll = self.quellen / pfad
        kennung, kopf = kennung_und_kopf(voll, groesse)
        endung = os.path.splitext(pfad)[1].lower()
        name = pfad.rsplit("/", 1)[-1]
        w = dict(kennung=kennung, art="video" if endung in VIDEO else "bild", aufnahme=None, datum_quelle=None,
                 kamera=None, breite=None, hoehe=None, dauer=None, miniatur=0)
        if w["art"] == "bild":
            self._bild_lesen(voll, kopf, w)
        else:
            self._video_lesen(voll, w)
        if not w["aufnahme"]:
            d = _name_datum(name)
            if d:
                w["aufnahme"], w["datum_quelle"] = d, "dateiname"
            else:
                w["aufnahme"], w["datum_quelle"] = datetime.fromtimestamp(mtime).isoformat(timespec="seconds"), "dateidatum"
        return w

    def _bild_lesen(self, voll: Path, kopf: bytes, w: dict):
        try:                                     # meist reicht der schon gelesene Kopf
            with Image.open(io.BytesIO(kopf)) as b:
                breite, hoehe = b.size
                exif = b.getexif()
        except Exception:                        # z. B. HEIC oder sehr großer EXIF-Block: Datei selbst öffnen
            with Image.open(voll) as b:
                breite, hoehe = b.size
                exif = b.getexif()
        ausrichtung = exif.get(0x0112, 1) if exif else 1
        if ausrichtung in (5, 6, 7, 8):
            breite, hoehe = hoehe, breite
        w["breite"], w["hoehe"] = breite, hoehe
        if exif:
            d = _exif_datum(exif)
            if d:
                w["aufnahme"], w["datum_quelle"] = d, "exif"
            hersteller, modell = (exif.get(0x010F) or "").strip(), (exif.get(0x0110) or "").strip()
            if modell:
                w["kamera"] = modell if modell.lower().startswith(hersteller.lower()[:4]) or not hersteller \
                    else f"{hersteller} {modell}"
        roh = _miniatur_aus_kopf(kopf)
        if roh:
            try:
                with Image.open(io.BytesIO(roh)) as m:
                    m.load()
                    m = m.convert("RGB")
                    if ausrichtung in DREHEN:  # Miniatur liegt wie der Sensor: gleich drehen wie das Bild
                        m = m.transpose(DREHEN[ausrichtung])
                    m.save(self.mini / f"{w['kennung']}.jpg", "JPEG", quality=85)
                    w["miniatur"] = 1
            except Exception:
                pass

    def _video_lesen_ffmpeg(self, voll: Path, w: dict):
        """Ohne ffprobe: Angaben aus der Ausgabe von „ffmpeg -i“ lesen (Dauer, Größe, Drehung, Aufnahmezeit, Modell)."""
        r = subprocess.run([self.ffmpeg, "-hide_banner", "-i", str(voll)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        t = r.stderr
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t)
        if m:
            w["dauer"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        elif "Invalid data" in t or "No such file" in t:
            raise RuntimeError(t.strip().splitlines()[-1][:200] if t.strip() else "ffmpeg")
        m = re.search(r"Stream #\S+.*?Video:.*?(\d{2,5})x(\d{2,5})", t)
        if m:
            br, ho = int(m[1]), int(m[2])
            d = re.search(r"rotat(?:e\s*:\s*|ion of )(-?\d+)", t)
            drehung = abs(int(d[1])) % 360 if d else 0
            w["breite"], w["hoehe"] = (ho, br) if drehung in (90, 270) else (br, ho)
        zeit = re.search(r"com\.apple\.quicktime\.creationdate\s*:\s*(\S+)", t) or re.search(r"creation_time\s*:\s*(\S+)", t)
        if zeit:
            try:
                d = datetime.fromisoformat(zeit[1].replace("Z", "+00:00"))
                if d.tzinfo:
                    d = d.astimezone().replace(tzinfo=None)
                if 1980 < d.year < 2100:
                    w["aufnahme"], w["datum_quelle"] = d.isoformat(timespec="seconds"), "video"
            except ValueError:
                pass
        modell = re.search(r"com\.apple\.quicktime\.model\s*:\s*(.+)", t) or re.search(r"\n\s*model\s*:\s*(.+)", t)
        if modell:
            w["kamera"] = modell[1].strip()

    def _video_lesen(self, voll: Path, w: dict):
        if not self.ffprobe:
            return self._video_lesen_ffmpeg(voll, w)
        r = subprocess.run([self.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                            str(voll)], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[:200] or "ffprobe")
        info = json.loads(r.stdout or "{}")
        fmt = info.get("format", {})
        try:
            w["dauer"] = float(fmt.get("duration"))
        except (TypeError, ValueError):
            pass
        for s in info.get("streams", []):
            if s.get("codec_type") == "video":
                br, ho = s.get("width"), s.get("height")
                drehung = abs(int((s.get("tags") or {}).get("rotate", 0) or 0))
                for sd in s.get("side_data_list", []) or []:
                    if "rotation" in sd:
                        drehung = abs(int(sd["rotation"]))
                w["breite"], w["hoehe"] = (ho, br) if drehung in (90, 270) else (br, ho)
                break
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        zeit = tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time")
        if zeit:
            try:
                d = datetime.fromisoformat(zeit.replace("Z", "+00:00"))
                if d.tzinfo:
                    d = d.astimezone().replace(tzinfo=None)
                if 1980 < d.year < 2100 and not (d.year == 1970):
                    w["aufnahme"], w["datum_quelle"] = d.isoformat(timespec="seconds"), "video"
            except ValueError:
                pass
        modell = tags.get("com.apple.quicktime.model") or tags.get("model")
        if modell:
            w["kamera"] = modell
