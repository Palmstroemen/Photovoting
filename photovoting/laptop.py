"""Laptop-Fassung: ein kleines Fenster statt Docker und Kommandozeile.

Beim ersten Start wählt man den Fotoordner (lokal oder ein verbundenes NAS-Laufwerk). Danach läuft der Server im
Hintergrund, das Fenster zeigt die Adresse für den Fernseher, den Fortschritt beim Einlesen und „Beenden“.
Einstellungen, Datenbank und Zwischenspeicher liegen im Benutzerordner (siehe datenordner()).
"""
from __future__ import annotations

import asyncio
import json
import locale
import os
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__

TEXTE = {
    "de": dict(
        titel="Photovoting", willkommen="Willkommen bei Photovoting!",
        erklaerung="Wähle den Ordner mit euren Fotos – auf diesem Rechner oder ein verbundenes NAS-Laufwerk. "
                   "Unterordner (z. B. Jahre, Urlaube) werden zu Ordnern in der Diaschau.",
        waehlen="Fotoordner wählen", fernseher="📺 Am Fernseher im Browser öffnen:", kopieren="Kopieren",
        kopiert="Kopiert ✓", handys="📱 Handys: einfach den QR-Code am Fernseher scannen.",
        ordner="Fotoordner:", aendern="Anderen Ordner …", hier="Fernseher-Ansicht hier öffnen", beenden="Beenden",
        einlesen="Fotos werden eingelesen: {fertig} von {gesamt} …", auflisten="Ordner werden durchsucht …",
        bereit="Bereit: {gesamt} Fotos und Videos.",
        hinweis="Fenster offen lassen, solange ihr schaut. Fragt die Firewall beim ersten Start, "
                "„Private Netzwerke“ erlauben – sonst finden die Handys den Rechner nicht.",
        fehlt="Der Ordner fehlt: {ordner}", neustart="Photovoting startet mit dem neuen Ordner neu …",
        keinport="Kein freier Port zwischen 8080 und 8099 gefunden.", version="Version {v}",
        oderpfad="Oder den Pfad des Ordners hier eintippen oder einfügen:", weiter="Weiter",
        keinordner="Diesen Ordner gibt es nicht.",
        machinweis="Tipp: Im Finder mit gedrückter Wahltaste (⌥) rechts auf den Ordner klicken → „… als Pfadname kopieren“."),
    "en": dict(
        titel="Photovoting", willkommen="Welcome to Photovoting!",
        erklaerung="Choose the folder with your photos – on this computer or a connected NAS drive. "
                   "Subfolders (e.g. years, holidays) become folders in the slideshow.",
        waehlen="Choose photo folder", fernseher="📺 Open in the TV's browser:", kopieren="Copy",
        kopiert="Copied ✓", handys="📱 Phones: simply scan the QR code on the TV.",
        ordner="Photo folder:", aendern="Other folder …", hier="Open TV view here", beenden="Quit",
        einlesen="Reading photos: {fertig} of {gesamt} …", auflisten="Searching folders …",
        bereit="Ready: {gesamt} photos and videos.",
        hinweis="Keep this window open while you watch. If the firewall asks on first start, allow "
                "“Private networks” – otherwise the phones can't find this computer.",
        fehlt="Folder missing: {ordner}", neustart="Photovoting restarts with the new folder …",
        keinport="No free port between 8080 and 8099.", version="Version {v}",
        oderpfad="Or type or paste the folder's path here:", weiter="Continue",
        keinordner="This folder doesn't exist.",
        machinweis="Tip: in Finder, right-click the folder while holding Option (⌥) → “Copy … as Pathname”."),
}


def sprache() -> str:
    try:
        if sys.platform == "win32":
            import ctypes
            import locale as _l
            name = _l.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
        elif sys.platform == "darwin":       # per Doppelklick gestartet: kein LANG, Sprache steht in den Mac-Einstellungen
            r = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5)
            name = r.stdout.replace("(", "").replace('"', "").strip().split(",")[0].strip() or \
                os.environ.get("LANG") or ""
        else:
            name = os.environ.get("LANG") or (locale.getlocale()[0] or "")
    except Exception:
        name = ""
    return "de" if name.lower().startswith("de") else "en"


def datenordner() -> Path:
    if sys.platform == "win32":
        basis = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return basis / "Photovoting"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Photovoting"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "photovoting"


def freier_port(start=8080, ende=8099) -> int | None:
    for p in range(start, ende + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    return None


def quellen_und_wurzeln(ordner: Path) -> tuple[Path, list[str]]:
    """Der gewählte Ordner wird zum obersten Ordner der Diaschau. Bei einem ganzen Laufwerk (D:\\) dessen Unterordner."""
    if ordner.parent == ordner or not ordner.name:
        return ordner, sorted(e.name for e in ordner.iterdir() if e.is_dir() and not e.name.startswith((".", "$", "#", "@")))
    return ordner.parent, [ordner.name]


class Steuerung:
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.t = TEXTE[sprache()]
        self.daten = datenordner()
        self.daten.mkdir(parents=True, exist_ok=True)
        self.einst_datei = self.daten / "laptop.json"
        try:
            self.einst = json.loads(self.einst_datei.read_text(encoding="utf-8"))
        except Exception:
            self.einst = {}
        self.raum = None
        self.port = None
        self.fenster = tk.Tk()
        self.fenster.title(self.t["titel"])
        try:                                    # Bildschirme mit hoher Auflösung: Umbruchbreiten mitskalieren
            self.faktor = max(1.0, float(self.fenster.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            self.faktor = 1.0
        self.fenster.resizable(True, False)
        try:
            self.fenster.iconphoto(True, tk.PhotoImage(file=str(Path(__file__).parent / "web" / "icon-64.png")))
        except Exception:
            pass
        self.fenster.protocol("WM_DELETE_WINDOW", self.beenden)

    # ---------------------------------------------------------------- Ablauf
    def los(self):
        self._nach_vorne()
        ordner = self.einst.get("ordner")
        if ordner and Path(ordner).is_dir():
            self._starten(Path(ordner))
        else:
            self._willkommen()          # Ordnerwahl im sichtbaren Fenster (macOS: Dialog hängt am Fenster)
        self.fenster.mainloop()

    def _nach_vorne(self):
        """Fenster sichtbar, in brauchbarer Größe und vorne – auf macOS sonst teils hinter anderen Fenstern."""
        self.fenster.deiconify()
        self.fenster.update_idletasks()
        self.fenster.lift()
        try:
            self.fenster.attributes("-topmost", True)
            self.fenster.after(400, lambda: self.fenster.attributes("-topmost", False))
        except Exception:
            pass
        self.fenster.focus_force()

    def _starten(self, ordner: Path):
        self.port = freier_port()
        if not self.port:
            self._meldung(self.t["keinport"])
            return
        self._oberflaeche(ordner)
        threading.Thread(target=self._server, args=(ordner,), daemon=True).start()
        self.fenster.after(1000, self._stand)

    def _willkommen(self):
        tk, ttk, t = self.tk, self.ttk, self.t
        self.fenster.minsize(int(520 * self.faktor), int(300 * self.faktor))
        r = ttk.Frame(self.fenster, padding=22)
        r.pack(fill="both", expand=True)
        self._willkommen_rahmen = r
        ttk.Label(r, text=t["willkommen"], font=("", 16, "bold")).pack(anchor="w")
        ttk.Label(r, text=t["erklaerung"], wraplength=int(500 * self.faktor)).pack(anchor="w", pady=(10, 18))
        ttk.Button(r, text=t["waehlen"] + " …", command=self._dialog).pack(anchor="w")
        ttk.Label(r, text=t["oderpfad"], foreground="#666").pack(anchor="w", pady=(20, 4))
        zeile = ttk.Frame(r)
        zeile.pack(fill="x")
        self.pfad = tk.StringVar()
        feld = ttk.Entry(zeile, textvariable=self.pfad)
        feld.pack(side="left", fill="x", expand=True)
        feld.bind("<Return>", lambda e: self._pfad_uebernehmen())
        ttk.Button(zeile, text=t["weiter"], command=self._pfad_uebernehmen).pack(side="left", padx=(8, 0))
        if sys.platform == "darwin":
            ttk.Label(r, text=t["machinweis"], foreground="#666", wraplength=int(500 * self.faktor)).pack(anchor="w", pady=(4, 0))
        self.fehler = tk.StringVar()
        ttk.Label(r, textvariable=self.fehler, foreground="#b00").pack(anchor="w", pady=(6, 0))
        self._nach_vorne()

    def _dialog(self):
        from tkinter import filedialog
        self._nach_vorne()
        start = self.einst.get("ordner") or str(Path.home() / "Pictures")
        if not Path(start).is_dir():
            start = str(Path.home())
        gewaehlt = filedialog.askdirectory(title=self.t["waehlen"], initialdir=start, mustexist=True, parent=self.fenster)
        if gewaehlt:
            self._ordner_setzen(Path(gewaehlt))

    def _pfad_uebernehmen(self):
        text = self.pfad.get().strip().strip("'\"")      # aus dem Finder gezogene Pfade kommen teils in Anführungszeichen
        p = Path(os.path.expanduser(text)) if text else None
        if not p or not p.is_dir():
            self.fehler.set(self.t["keinordner"])
            return
        self._ordner_setzen(p)

    def _ordner_setzen(self, ordner: Path):
        self.einst["ordner"] = str(ordner)
        self.einst_datei.write_text(json.dumps(self.einst, ensure_ascii=False, indent=1), encoding="utf-8")
        if getattr(self, "_willkommen_rahmen", None):
            self._willkommen_rahmen.destroy()
            self._willkommen_rahmen = None
            self._starten(ordner)
        else:                               # Ordner gewechselt, Server läuft schon: neu starten
            self.stand.set(self.t["neustart"])
            self.fenster.update()
            neu_starten()

    def _server(self, ordner: Path):
        from aiohttp import web
        from .server import bauen
        os.environ.setdefault("PV_PORT", str(self.port))
        quellen, wurzeln = quellen_und_wurzeln(ordner)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        app, self.raum = bauen(self.daten, quellen, wurzeln, self.port)
        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", self.port).start())
        loop.run_forever()

    # ---------------------------------------------------------------- Fenster
    def _oberflaeche(self, ordner: Path):
        tk, ttk, t = self.tk, self.ttk, self.t
        rahmen = ttk.Frame(self.fenster, padding=18)
        rahmen.pack(fill="both", expand=True)
        ttk.Label(rahmen, text=t["fernseher"], font=("", 12, "bold")).pack(anchor="w")
        zeile = ttk.Frame(rahmen)
        zeile.pack(fill="x", pady=(6, 4))
        self.adresse = tk.StringVar(value="…")
        feld = ttk.Entry(zeile, textvariable=self.adresse, font=("", 14), width=30, state="readonly")
        feld.pack(side="left", fill="x", expand=True)
        self.kopier_knopf = ttk.Button(zeile, text=t["kopieren"], command=self._kopieren)
        self.kopier_knopf.pack(side="left", padx=(8, 0))
        ttk.Label(rahmen, text=t["handys"], wraplength=int(520 * self.faktor)).pack(anchor="w", pady=(2, 14))
        ttk.Label(rahmen, text=t["ordner"], font=("", 11, "bold")).pack(anchor="w")
        zeile2 = ttk.Frame(rahmen)
        zeile2.pack(fill="x", pady=(4, 4))
        ttk.Label(zeile2, text=str(ordner), wraplength=int(380 * self.faktor)).pack(side="left", fill="x", expand=True)
        ttk.Button(zeile2, text=t["aendern"], command=self._ordner_aendern).pack(side="left", padx=(8, 0))
        self.stand = tk.StringVar(value=t["auflisten"])
        ttk.Label(rahmen, textvariable=self.stand, foreground="#666").pack(anchor="w", pady=(4, 12))
        knoepfe = ttk.Frame(rahmen)
        knoepfe.pack(fill="x")
        ttk.Button(knoepfe, text=t["hier"], command=self._hier_oeffnen).pack(side="left")
        ttk.Button(knoepfe, text=t["beenden"], command=self.beenden).pack(side="right")
        ttk.Label(rahmen, text=t["hinweis"], wraplength=int(520 * self.faktor), foreground="#666").pack(anchor="w", pady=(16, 0))
        ttk.Label(rahmen, text=t["version"].format(v=__version__), foreground="#999").pack(anchor="e", side="bottom")

    def _stand(self):
        r = self.raum
        if r:
            self.adresse.set(r.adresse.rstrip("/") + "/tv")
            s = r.bestand.katalog.stand
            gelistet, offen = s.get("gelistet") or 0, s.get("offen") or 0
            if s.get("phase") == "auflisten" and not gelistet:
                self.stand.set(self.t["auflisten"])
            elif offen:
                self.stand.set(self.t["einlesen"].format(fertig=max(0, gelistet - offen), gesamt=gelistet))
            else:
                self.stand.set(self.t["bereit"].format(gesamt=gelistet))
        self.fenster.after(1500, self._stand)

    def _kopieren(self):
        self.fenster.clipboard_clear()
        self.fenster.clipboard_append(self.adresse.get())
        self.kopier_knopf.configure(text=self.t["kopiert"])
        self.fenster.after(1500, lambda: self.kopier_knopf.configure(text=self.t["kopieren"]))

    def _hier_oeffnen(self):
        webbrowser.open(f"http://localhost:{self.port}/tv")

    def _ordner_aendern(self):
        self._dialog()

    def _meldung(self, text):
        from tkinter import messagebox
        messagebox.showerror(self.t["titel"], text, parent=self.fenster)
        self.fenster.destroy()

    def beenden(self):
        self.fenster.destroy()
        os._exit(0)


def selbsttest() -> int:
    """Prüft die fertige Programmdatei ohne Fenster: Testfotos und -video anlegen, Server starten, Katalog und
    Fernseher-Seite prüfen. Ergebnis in selbsttest.txt im aktuellen Ordner; Rückgabewert 0 = in Ordnung."""
    import tempfile
    import time
    import urllib.request
    from PIL import Image
    from . import programme
    zeilen, ok = [], True
    def notiere(text):
        zeilen.append(text)
    try:
        basis = Path(tempfile.mkdtemp(prefix="pv-selbsttest-"))
        fotos = basis / "Fotos" / "2025-07 Urlaub"
        fotos.mkdir(parents=True)
        for i, farbe in enumerate(((200, 120, 60), (60, 120, 200))):
            Image.new("RGB", (1200, 800), farbe).save(fotos / f"2025-07-1{i} 10.00.00 Test.jpg")
        r = subprocess.run([programme.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=2",
                            "-metadata", "creation_time=2025-07-12T09:00:00Z", "-pix_fmt", "yuv420p", str(fotos / "VID_test.mp4")],
                           capture_output=True, text=True, timeout=120)
        notiere(f"ffmpeg: {programme.ffmpeg()} -> {'ok' if r.returncode == 0 else r.stderr[:200]}")
        port = freier_port(8180, 8199)
        st = Steuerung.__new__(Steuerung)
        st.port, st.raum, st.daten = port, None, basis / "daten"
        st.daten.mkdir()
        threading.Thread(target=st._server, args=(basis / "Fotos",), daemon=True).start()
        for _ in range(90):
            time.sleep(1)
            if st.raum and st.raum.bestand.katalog.stand.get("gelistet") and not st.raum.bestand.katalog.stand.get("offen"):
                break
        stand = st.raum.bestand.katalog.stand if st.raum else {}
        notiere(f"Katalog: {stand}")
        ok &= stand.get("gelistet") == 3
        code = urllib.request.urlopen(f"http://127.0.0.1:{port}/tv", timeout=20).status
        notiere(f"Fernseher-Seite: {code}")
        ok &= code == 200
        import sqlite3
        video = sqlite3.connect(st.daten / "photovoting.db").execute(
            "SELECT aufnahme, breite, hoehe, dauer FROM dateien WHERE art='video'").fetchall()
        notiere(f"Video: {video}")
        ok &= bool(video) and video[0][3] is not None
    except Exception as e:
        ok = False
        notiere(f"Fehler: {type(e).__name__}: {e}")
    notiere("ERGEBNIS: " + ("OK" if ok else "FEHLER"))
    Path("selbsttest.txt").write_text("\n".join(zeilen) + "\n", encoding="utf-8")
    return 0 if ok else 1


def neu_starten():
    if getattr(sys, "frozen", False):
        befehl = [sys.executable] + sys.argv[1:]
    else:
        befehl = [sys.executable, "-m", "photovoting", "laptop"]
    subprocess.Popen(befehl, close_fds=True)
    os._exit(0)


def main():
    daten = datenordner()
    daten.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or getattr(sys, "frozen", False):   # ohne Konsole: Ausgaben in eine Protokolldatei
        log = open(daten / "photovoting.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    print(f"--- Photovoting {__version__} (Laptop-Fassung)", flush=True)
    Steuerung().los()
