"""Notizen in eine Foto-App zurückschreiben – austauschbarer Baustein je App.

Die Notiz liegt immer in der eigenen Datenbank (Tabelle `notizen`). Ist ein Baustein eingeschaltet
(PV_FOTOAPP=synology), überträgt er sie in das Beschreibungsfeld der App. Originaldateien werden nie verändert.

Regeln, damit nichts verloren geht:
- Geschrieben wird nur, wenn das Beschreibungsfeld leer ist (Leerzeichen oder Kamera-Standardtexte wie
  „OLYMPUS DIGITAL CAMERA“ zählen als leer) oder noch genau das enthält, was wir zuletzt
  hineingeschrieben haben. Hat jemand in der App selbst eine Beschreibung eingetragen, bleibt sie stehen
  (Konflikt, wird protokolliert).
- Wird eine Notiz gelöscht, wird das Feld nur geleert, wenn dort noch unser Text steht.
- Jede Übertragung steht in der Tabelle `rueckschrieb` (was, wohin, wann).
- Nur Dateien unter PV_FOTOAPP_BEREICH (Standard: photo/Archiv) werden angefasst.

Synology Photos: Die Freigabe (z. B. „photo“) ist dort der „gemeinsame Bereich“. Das Konto braucht in
Synology Photos die Rolle „Manager“ für den gemeinsamen Bereich. Die Schnittstelle ist nicht offiziell
dokumentiert; benutzt werden SYNO.API.Auth (login/logout), SYNO.FotoTeam.Browse.Folder (list, v2) und
SYNO.FotoTeam.Browse.Item (list, get, set mit description als JSON-Text, v1) – erprobt am 22.12.2026.
"""
import json
import os
import sqlite3
import ssl
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path


class SynologyPhotos:
    name = "synology"

    def __init__(self, ip: str, benutzer: str, passwort: str, freigabe: str):
        self.basis = os.environ.get("PV_FOTOAPP_URL") or f"https://{ip}:5001"
        self.benutzer, self.passwort, self.freigabe = benutzer, passwort, freigabe.strip("/")
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False          # NAS im Heimnetz mit selbst ausgestelltem Zertifikat
        self.ctx.verify_mode = ssl.CERT_NONE
        self.sid = None
        self._ordner: dict[str, int] = {}        # "/Archiv/2025" -> Ordner-ID
        self._fotos: dict[int, dict[str, int]] = {}  # Ordner-ID -> Dateiname -> Foto-ID

    def _rufen(self, **p) -> dict:
        daten = urllib.parse.urlencode(p).encode()
        with urllib.request.urlopen(self.basis + "/webapi/entry.cgi", daten, timeout=60,
                                    context=self.ctx if self.basis.startswith("https") else None) as r:
            return json.load(r)

    def _api(self, name: str, methode: str, version: int, **p) -> dict:
        r = self._rufen(api=name, method=methode, version=version, _sid=self.sid, **p)
        if not r.get("success"):
            raise RuntimeError(f"{name}.{methode}: Fehler {r.get('error')}")
        return r["data"]

    def anmelden(self):
        r = self._rufen(api="SYNO.API.Auth", version=7, method="login", account=self.benutzer,
                        passwd=self.passwort, format="sid")
        if not r.get("success"):
            raise RuntimeError(f"Anmeldung bei Synology Photos fehlgeschlagen: Fehler {r.get('error')}")
        self.sid = r["data"]["sid"]
        self._ordner, self._fotos = {}, {}

    def abmelden(self):
        if self.sid:
            try:
                self._rufen(api="SYNO.API.Auth", version=7, method="logout", _sid=self.sid)
            except Exception:
                pass
        self.sid = None

    def _ordner_id(self, name: str) -> int | None:
        """name wie "/Archiv/2025/2025-07"; wird Ebene für Ebene gesucht und zwischengespeichert."""
        if name in ("", "/"):
            return 1
        if name in self._ordner:
            return self._ordner[name]
        eltern = name.rsplit("/", 1)[0] or "/"
        eid = self._ordner_id(eltern)
        if eid is None:
            return None
        start = 0
        while True:
            liste = self._api("SYNO.FotoTeam.Browse.Folder", "list", 2, id=eid, offset=start, limit=500)["list"]
            for f in liste:
                self._ordner[f["name"]] = f["id"]
            if len(liste) < 500:
                break
            start += 500
        return self._ordner.get(name)

    def _foto_id(self, oid: int, datei: str) -> int | None:
        if oid not in self._fotos:
            fotos, start = {}, 0
            while True:
                liste = self._api("SYNO.FotoTeam.Browse.Item", "list", 1, folder_id=oid, offset=start, limit=500)["list"]
                fotos.update({i["filename"]: i["id"] for i in liste})
                if len(liste) < 500:
                    break
                start += 500
            self._fotos[oid] = fotos
        return self._fotos[oid].get(datei)

    def finden(self, pfad: str) -> int | None:
        """pfad relativ zu den Quellen, z. B. photo/Archiv/2025/x.jpg -> Foto-ID in Synology Photos."""
        teile = pfad.strip("/").split("/")
        if teile[0] != self.freigabe or len(teile) < 2:
            return None
        oid = self._ordner_id("/" + "/".join(teile[1:-1]) if len(teile) > 2 else "/")
        return self._foto_id(oid, teile[-1]) if oid is not None else None

    def lesen(self, fid: int) -> str:
        d = self._api("SYNO.FotoTeam.Browse.Item", "get", 1, id=json.dumps([fid]), additional=json.dumps(["description"]))
        return (d["list"][0].get("additional") or {}).get("description") or ""

    def schreiben(self, fid: int, text: str):
        self._api("SYNO.FotoTeam.Browse.Item", "set", 1, id=json.dumps([fid]), description=json.dumps(text))


def baustein():
    """Liefert den eingeschalteten Baustein oder None (dann bleiben Notizen nur in Photovoting)."""
    art = os.environ.get("PV_FOTOAPP", "").strip().lower()
    if art == "synology":
        return SynologyPhotos(os.environ["NAS_IP"], os.environ["NAS_BENUTZER"], os.environ["NAS_PASSWORT"],
                              os.environ.get("NAS_FREIGABE", "photo"))
    return None


# Was Kameras selbst ins Beschreibungsfeld schreiben, zählt als leer (darf überschrieben werden).
KAMERA_TEXTE = {"olympus digital camera", "sony dsc", "digital camera", "default", "image", "minolta digital camera",
                "kodak digital still camera", "samsung digital camera", "sanyo digital camera", "camera", "exif_jpeg_picture"}


def _kamera_fuellsel(text: str) -> bool:
    t = (text or "").strip().lower()
    return not t or t in KAMERA_TEXTE


class Rueckschreiber:
    """Gleicht Notizen mit der Foto-App ab: beim Start, nach jeder geänderten Notiz (kurz verzögert) und stündlich."""

    def __init__(self, daten: Path, app):
        self.db = daten / "photovoting.db"
        self.app = app
        self.bereich = [b.strip("/") for b in os.environ.get("PV_FOTOAPP_BEREICH", "photo/Archiv").split("|") if b.strip()]
        self.anstoss = threading.Event()
        self.stand = dict(geschrieben=0, geleert=0, konflikte=0, nicht_gefunden=0, fehler="", zuletzt="")
        with self._con() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS rueckschrieb (
                sha TEXT, app TEXT, pfad TEXT, foto_id INTEGER, text TEXT, zeit TEXT, ergebnis TEXT,
                PRIMARY KEY (sha, app, pfad))""")

    def _con(self):
        return sqlite3.connect(self.db, timeout=30)

    def starten(self):
        threading.Thread(target=self._schleife, daemon=True, name="rueckschreiben").start()

    def anstossen(self):
        self.anstoss.set()

    def _schleife(self):
        time.sleep(20)
        while True:
            try:
                self.abgleichen()
            except Exception as e:
                self.stand["fehler"] = str(e)[:200]
                print("Rückschreiben:", e, flush=True)
            self.anstoss.wait(3600)
            if self.anstoss.is_set():
                time.sleep(10)          # mehrere Notizen kurz hintereinander zusammenfassen
            self.anstoss.clear()

    def _im_bereich(self, pfad: str) -> bool:
        return any(pfad == b or pfad.startswith(b + "/") for b in self.bereich)

    def abgleichen(self):
        with self._con() as con:
            notizen = dict(con.execute("SELECT sha, text FROM notizen WHERE text != ''"))
            # aktuelle Pfade aus dem Katalog: eine Notiz gilt für alle Kopien im Bereich
            pfade: dict[str, list[str]] = {}
            for sha, pfad in con.execute("SELECT kennung, pfad FROM dateien WHERE kennung IS NOT NULL"):
                if self._im_bereich(pfad):
                    pfade.setdefault(sha, []).append(pfad)
            bisher = {(sha, pfad): (fid, text) for sha, pfad, fid, text in con.execute(
                "SELECT sha, pfad, foto_id, text FROM rueckschrieb WHERE app=? AND ergebnis IN ('geschrieben','leer')",
                (self.app.name,))}
        soll: dict[tuple, str] = {}
        for sha, text in notizen.items():
            for pfad in pfade.get(sha, []):
                soll[(sha, pfad)] = text
        for schluessel, (fid, text) in bisher.items():   # gelöschte Notizen: unseren Text wieder entfernen
            if schluessel not in soll and text:
                soll[schluessel] = ""
        arbeit = [(k, t) for k, t in soll.items() if bisher.get(k, (None, ""))[1] != t]
        if not arbeit:
            self.stand["zuletzt"] = datetime.now().isoformat(timespec="seconds")
            return
        self.app.anmelden()
        try:
            for (sha, pfad), text in arbeit:
                ergebnis, fid = self._eins(sha, pfad, text, bisher.get((sha, pfad), (None, ""))[1])
                with self._con() as con:
                    con.execute("INSERT OR REPLACE INTO rueckschrieb VALUES (?,?,?,?,?,?,?)",
                                (sha, self.app.name, pfad, fid, text if ergebnis in ("geschrieben", "leer") else
                                 bisher.get((sha, pfad), (None, ""))[1], datetime.now().isoformat(timespec="seconds"),
                                 ergebnis))
        finally:
            self.app.abmelden()
        self.stand["zuletzt"] = datetime.now().isoformat(timespec="seconds")
        self.stand["fehler"] = ""
        print(f"Rückschreiben ({self.app.name}): {self.stand}", flush=True)

    def _eins(self, sha: str, pfad: str, text: str, unser_alter_text: str) -> tuple[str, int | None]:
        fid = self.app.finden(pfad)
        if fid is None:
            self.stand["nicht_gefunden"] += 1
            return "nicht gefunden", None
        jetzt = self.app.lesen(fid)
        if _kamera_fuellsel(jetzt):
            jetzt = ""
        if jetzt and jetzt != unser_alter_text and jetzt != text:
            self.stand["konflikte"] += 1        # dort hat jemand selbst etwas eingetragen: nicht überschreiben
            return "konflikt", fid
        if jetzt != text:
            self.app.schreiben(fid, text)
        if text:
            self.stand["geschrieben"] += 1
            return "geschrieben", fid
        self.stand["geleert"] += 1
        return "leer", fid
