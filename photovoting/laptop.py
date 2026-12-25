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
        titel="Photovoting", unterzeile="Der Fotoabend für die ganze Familie",
        willkommen="Willkommen!",
        erklaerung="Wähle zuerst den Ordner mit euren Fotos – auf diesem Rechner oder ein verbundenes NAS-Laufwerk. "
                   "Unterordner (z. B. Jahre, Urlaube) werden zu Ordnern in der Diaschau.",
        waehlen="Fotoordner wählen …", oderpfad="Oder den Pfad des Ordners hier eintippen oder einfügen:",
        weiter="Weiter", keinordner="Diesen Ordner gibt es nicht.",
        wechseln="Anderen Fotoordner wählen", hoeher="↑ Eine Ebene höher", abbrechen="Abbrechen",
        wechsel_erkl="Wähle einen anderen Ordner oder kürze den Pfad unten. Unterordner werden zu Ordnern in der Diaschau.",
        machinweis="Tipp: Im Finder mit gedrückter Wahltaste (⌥) rechts auf den Ordner klicken → „… als Pfadname kopieren“.",
        s1_titel="WLAN-Zugriff erlauben",
        s1_mac="Für die Kommunikation mit den Handys braucht die App Zugriff aufs WLAN. Fragt dein Mac nach dem "
               "Admin-Passwort, gib es bitte ein – damit wird das eingerichtet.",
        s1_win="Für die Kommunikation mit den Handys braucht die App Zugriff aufs WLAN. Fragt die Windows-Firewall, "
               "bitte „Private Netzwerke“ erlauben.",
        s1_linux="Für die Kommunikation mit den Handys braucht die App Zugriff aufs WLAN. Läuft eine Firewall, "
                 "muss Port {port} im Heimnetz offen sein.",
        s1_ok="✓ Ein Handy ist verbunden – das WLAN klappt.",
        fw_blockiert="Die Mac-Firewall blockiert Photovoting noch – so finden die Handys den Mac nicht. "
                     "Öffne die Firewall-Einstellungen, klicke auf „Firewall-Optionen“ und stelle bei Photovoting "
                     "„Eingehende Verbindungen erlauben“ ein.",
        fw_fehlt="Die Freigabe in der Mac-Firewall fehlt noch. Öffne die Firewall-Einstellungen → „Firewall-Optionen“ → „+“, "
                 "wähle Photovoting und stelle „Eingehende Verbindungen erlauben“ ein.",
        fw_knopf="Firewall-Einstellungen öffnen",
        s2_titel="Hauptbild wählen",
        s2_text="Nutze diesen Rechner als gemeinsames Hauptbild – zum Beispiel mit einem HDMI-Kabel an Fernseher oder Beamer:",
        hier="Hier am Bildschirm starten",
        s2_tv="Oder gib im Browser deines Smart-TV diese Adresse ein:",
        s2_ok="✓ Das Hauptbild ist verbunden.",
        lesezeichen="Tipp: Speichere die Adresse am Fernseher als Lesezeichen – dann geht's beim nächsten Mal schneller.",
        s3_titel="Spielleiter werden",
        s3_text="Scanne dann selbst als Erste(r) den QR-Code am Hauptbild. Damit wirst du Spielleiter und bekommst "
                "Sonderfunktionen, die die anderen Mitspieler nicht haben. Danach scannen alle anderen.",
        s3_ok="✓ Spielleiter: {name}",
        ordner="Fotoordner: {ordner}", aendern="Anderer Ordner …", beenden="Beenden",
        einlesen="Fotos werden eingelesen: {fertig} von {gesamt} …", auflisten="Ordner werden durchsucht …",
        bereit="Bereit: {gesamt} Fotos und Videos.",
        offen="Fenster offen lassen, solange ihr schaut.",
        fehlt="Der Ordner fehlt: {ordner}", neustart="Photovoting startet mit dem neuen Ordner neu …",
        keinport="Kein freier Port zwischen 8080 und 8099 gefunden.", version="Version {v}"),
    "en": dict(
        titel="Photovoting", unterzeile="Photo night for the whole family",
        willkommen="Welcome!",
        erklaerung="First choose the folder with your photos – on this computer or a connected NAS drive. "
                   "Subfolders (e.g. years, holidays) become folders in the slideshow.",
        waehlen="Choose photo folder …", oderpfad="Or type or paste the folder's path here:",
        weiter="Continue", keinordner="This folder doesn't exist.",
        wechseln="Choose another photo folder", hoeher="↑ One level up", abbrechen="Cancel",
        wechsel_erkl="Pick another folder or shorten the path below. Subfolders become folders in the slideshow.",
        machinweis="Tip: in Finder, right-click the folder while holding Option (⌥) → “Copy … as Pathname”.",
        s1_titel="Allow Wi-Fi access",
        s1_mac="To talk to the phones, the app needs access to your Wi-Fi. If your Mac asks for the admin "
               "password, please enter it – that sets it up.",
        s1_win="To talk to the phones, the app needs access to your Wi-Fi. If Windows Firewall asks, "
               "please allow “Private networks”.",
        s1_linux="To talk to the phones, the app needs access to your Wi-Fi. If a firewall is running, "
                 "port {port} must be open on your home network.",
        s1_ok="✓ A phone is connected – Wi-Fi works.",
        fw_blockiert="The Mac firewall is still blocking Photovoting – the phones can't find this Mac. "
                     "Open the firewall settings, click “Firewall Options” and set Photovoting to "
                     "“Allow incoming connections”.",
        fw_fehlt="Photovoting isn't allowed in the Mac firewall yet. Open the firewall settings → “Firewall Options” → “+”, "
                 "choose Photovoting and set “Allow incoming connections”.",
        fw_knopf="Open firewall settings",
        s2_titel="Choose the main screen",
        s2_text="Use this computer as the shared main screen – for example with an HDMI cable to a TV or projector:",
        hier="Start on this screen",
        s2_tv="Or enter this address in your smart TV's browser:",
        s2_ok="✓ The main screen is connected.",
        lesezeichen="Tip: bookmark this address on the TV – it's quicker next time.",
        s3_titel="Become the game master",
        s3_text="Then be the first to scan the QR code on the main screen. That makes you the game master, with "
                "special controls the other players don't have. After that, everyone else scans.",
        s3_ok="✓ Game master: {name}",
        ordner="Photo folder: {ordner}", aendern="Other folder …", beenden="Quit",
        einlesen="Reading photos: {fertig} of {gesamt} …", auflisten="Searching folders …",
        bereit="Ready: {gesamt} photos and videos.",
        offen="Keep this window open while you watch.",
        fehlt="Folder missing: {ordner}", neustart="Photovoting restarts with the new folder …",
        keinport="No free port between 8080 and 8099.", version="Version {v}"),
}

# Farben wie in der App
GRUND, FLAECHE, LINIE, TINTE, LEISE, AKZENT, AKZENT_HELL, OK, FEHLER = (
    "#111113", "#1e1e22", "#2c2c32", "#f4f1ea", "#a9a69f", "#e8b04a", "#f2c46a", "#3fae6a", "#e5486a")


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
            if sys.platform != "win32":     # wie der Server selbst: alte Verbindungen (TIME_WAIT) blockieren nicht
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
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


def mac_firewall() -> str | None:
    """Stand der macOS-Firewall für diese App, ohne Admin-Rechte: "aus", "erlaubt", "blockiert", "fehlt" oder None.
    Die Systemabfrage kommt nur einmal; wird sie weggeklickt oder die App geschlossen, kommt sie nicht wieder –
    dann muss man die Freigabe in den Einstellungen setzen."""
    if sys.platform != "darwin":
        return None
    fw = "/usr/libexec/ApplicationFirewall/socketfilterfw"
    def frag(*a):
        return subprocess.run([fw, *a], capture_output=True, text=True, timeout=10).stdout.lower()
    try:
        if "disabled" in frag("--getglobalstate") or "state = 0" in frag("--getglobalstate"):
            return "aus"
        if "enabled" in frag("--getblockall") and "disabled" not in frag("--getblockall"):
            return "blockiert"
        exe = Path(sys.executable).resolve()
        app = next((p for p in exe.parents if p.suffix == ".app"), exe)
        antwort = frag("--getappblocked", str(app))
        if "not part" in antwort or "not found" in antwort or "no such" in antwort or not antwort.strip():
            return "fehlt"
        if "permitted" in antwort or "allow" in antwort or "not blocked" in antwort:
            return "erlaubt"
        if "blocked" in antwort:
            return "blockiert"
    except Exception:
        return None
    return None


def firewall_einstellungen_oeffnen():
    for ziel in ("x-apple.systempreferences:com.apple.preference.security?Firewall",
                 "x-apple.systempreferences:com.apple.Network-Settings.extension?Firewall"):
        if subprocess.run(["open", ziel], capture_output=True).returncode == 0:
            return


# Hinweis: keine Emojis im Fenster – Tk unter Linux bleibt an Farb-Emoji-Schriften hängen.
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
        self.fenster.configure(bg=GRUND)
        try:                                    # Bildschirme mit hoher Auflösung: Umbruchbreiten mitskalieren
            self.faktor = max(1.0, float(self.fenster.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            self.faktor = 1.0
        self.fenster.resizable(True, True)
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
        self.port = None
        alter = os.environ.pop("PV_NEUSTART_PORT", "") or "8080"   # 8080 ist evtl. noch kurz vom Vorgänger belegt
        if alter.isdigit():                 # nach Ordnerwechsel: denselben Port wieder nehmen, sobald der alte frei ist
            import time
            for _ in range(50):
                self.port = freier_port(int(alter), int(alter))
                if self.port:
                    break
                time.sleep(0.1)
        self.port = self.port or freier_port()
        if not self.port:
            self._meldung(self.t["keinport"])
            return
        self._oberflaeche(ordner)
        threading.Thread(target=self._server, args=(ordner,), daemon=True).start()
        self.fenster.after(1000, self._stand)

    # ---------------------------------------------------------------- Bausteine im App-Stil
    def _schrift(self, groesse, *art):
        return ("Helvetica", int(groesse), *art)

    def _text(self, eltern, text="", groesse=12, farbe=TINTE, art=(), breite=None, var=None, bg=None, **pack):
        lab = self.tk.Label(eltern, text=text, textvariable=var, fg=farbe, bg=bg or eltern["bg"],
                            font=self._schrift(groesse, *art), justify="left", anchor="w",
                            wraplength=int((breite or 0) * self.faktor))
        lab.pack(anchor="w", **pack)
        return lab

    def _knopf(self, eltern, text, befehl, haupt=True, groesse=13, **pack):
        """Knopf aus einem Label: tk.Button ignoriert auf dem Mac Hintergrundfarben."""
        bg, hell, fg = (AKZENT, AKZENT_HELL, GRUND) if haupt else (LINIE, "#3a3a42", TINTE)
        k = self.tk.Label(eltern, text=text, bg=bg, fg=fg, font=self._schrift(groesse, "bold"),
                          padx=int(16 * self.faktor), pady=int(8 * self.faktor), cursor="hand2")
        k.bind("<Button-1>", lambda e: befehl())
        k.bind("<Enter>", lambda e: k.configure(bg=hell))
        k.bind("<Leave>", lambda e: k.configure(bg=bg))
        if pack:
            k.pack(**pack)
        return k

    def _kopf(self, eltern):
        kopf = self.tk.Frame(eltern, bg=GRUND)
        kopf.pack(fill="x", pady=(0, 12))
        try:
            self._logo = self.tk.PhotoImage(file=str(Path(__file__).parent / "web" / "icon-128.png"))
            self.tk.Label(kopf, image=self._logo, bg=GRUND).pack(side="left", padx=(0, 18))
        except Exception:
            pass
        rechts = self.tk.Frame(kopf, bg=GRUND)
        rechts.pack(side="left", fill="x", expand=True)
        self._text(rechts, self.t["titel"], 26, TINTE, ("bold",))
        self._text(rechts, self.t["unterzeile"], 14, AKZENT)

    def _schritt(self, eltern, nummer, titel):
        """Ein nummerierter Schritt; gibt den Inhaltsbereich zurück."""
        zeile = self.tk.Frame(eltern, bg=FLAECHE, padx=int(16 * self.faktor), pady=int(10 * self.faktor))
        zeile.pack(fill="x", pady=(0, 8))
        self.tk.Label(zeile, text=str(nummer), bg=AKZENT, fg=GRUND, font=self._schrift(16, "bold"),
                      width=2).pack(side="left", anchor="n", padx=(0, 14))
        inhalt = self.tk.Frame(zeile, bg=FLAECHE)
        inhalt.pack(side="left", fill="x", expand=True)
        self._text(inhalt, titel, 15, TINTE, ("bold",), pady=(0, 4))
        return inhalt

    def _willkommen(self, wechsel: bool = False):
        """Ordnerwahl. wechsel=True: aus der laufenden App heraus, mit dem bisherigen Pfad zum Kürzen und Abbrechen."""
        tk, t = self.tk, self.t
        r = tk.Frame(self.fenster, bg=GRUND, padx=int(28 * self.faktor), pady=int(24 * self.faktor))
        r.pack(fill="both", expand=True)
        self._willkommen_rahmen = r
        self._kopf(r)
        inhalt = self._schritt(r, "★", t["wechseln"] if wechsel else t["willkommen"])
        self._text(inhalt, t["wechsel_erkl"] if wechsel else t["erklaerung"], 12, LEISE, breite=540, pady=(0, 14))
        self._knopf(inhalt, t["waehlen"], self._dialog, anchor="w")
        self._text(inhalt, t["oderpfad"], 11, LEISE, breite=540, pady=(18, 4))
        zeile = tk.Frame(inhalt, bg=FLAECHE)
        zeile.pack(fill="x")
        self.pfad = tk.StringVar()
        feld = tk.Entry(zeile, textvariable=self.pfad, bg=GRUND, fg=TINTE, insertbackground=TINTE, relief="flat",
                        font=self._schrift(12), highlightthickness=1, highlightbackground=LINIE, highlightcolor=AKZENT)
        feld.pack(side="left", fill="x", expand=True, ipady=int(5 * self.faktor))
        feld.bind("<Return>", lambda e: self._pfad_uebernehmen())
        self._knopf(zeile, t["weiter"], self._pfad_uebernehmen, haupt=False, groesse=12, side="left", padx=(8, 0))
        if wechsel:
            self.pfad.set(self.einst.get("ordner") or "")
            feld.icursor("end")
            feld.after(50, lambda: feld.xview_moveto(1.0))
            unten = tk.Frame(inhalt, bg=FLAECHE)
            unten.pack(fill="x", pady=(8, 0))
            self._knopf(unten, t["hoeher"], self._ebene_hoeher, haupt=False, groesse=12, side="left")
            self._knopf(unten, t["abbrechen"], self._wechsel_abbrechen, haupt=False, groesse=12, side="right")
        if sys.platform == "darwin":
            self._text(inhalt, t["machinweis"], 11, LEISE, breite=540, pady=(6, 0))
        self.fehler = tk.StringVar()
        self._text(inhalt, var=self.fehler, groesse=12, farbe=FEHLER, pady=(6, 0))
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
        if getattr(self, "_willkommen_rahmen", None) and not getattr(self, "_haupt_rahmen", None):
            self._willkommen_rahmen.destroy()
            self._willkommen_rahmen = None
            self._starten(ordner)
        else:                               # Ordner gewechselt, Server läuft schon: neu starten
            if getattr(self, "_willkommen_rahmen", None):
                self._wechsel_abbrechen()
            self.stand.set(self.t["neustart"])
            self.fenster.update()
            neu_starten(self.port)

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
        tk, t = self.tk, self.t
        r = tk.Frame(self.fenster, bg=GRUND, padx=int(24 * self.faktor), pady=int(18 * self.faktor))
        r.pack(fill="both", expand=True)
        self._haupt_rahmen = r
        self._kopf(r)

        s1 = self._schritt(r, 1, t["s1_titel"])
        text1 = t["s1_mac"] if sys.platform == "darwin" else t["s1_win"] if sys.platform == "win32" else t["s1_linux"]
        self._text(s1, text1.format(port=self.port), 12, LEISE, breite=560)
        self.ok1 = tk.StringVar()
        self._text(s1, var=self.ok1, groesse=12, farbe=OK, art=("bold",))
        self.fw_rahmen = tk.Frame(s1, bg=FLAECHE)          # nur sichtbar, solange die Mac-Firewall nicht freigegeben ist
        self.fw_text = tk.StringVar()
        self._text(self.fw_rahmen, var=self.fw_text, groesse=12, farbe=AKZENT, breite=560, pady=(6, 8))
        self._knopf(self.fw_rahmen, t["fw_knopf"], firewall_einstellungen_oeffnen, groesse=12, anchor="w")
        self.fw_stand, self._fw_zeit = None, 0.0
        self.firewall = mac_firewall

        s2 = self._schritt(r, 2, t["s2_titel"])
        self._text(s2, t["s2_text"], 12, LEISE, breite=560, pady=(0, 10))
        self._knopf(s2, t["hier"], self._hier_oeffnen, anchor="w")
        self._text(s2, t["s2_tv"], 12, LEISE, breite=560, pady=(14, 6))
        zeile = tk.Frame(s2, bg=FLAECHE)
        zeile.pack(fill="x")
        self.adresse = tk.StringVar(value="…")
        try:
            from tkinter import font as tkfont
            mono = tkfont.nametofont("TkFixedFont").actual()["family"]
        except Exception:
            mono = "Courier"
        tk.Label(zeile, textvariable=self.adresse, bg=GRUND, fg=AKZENT, font=(mono, 17, "bold"),
                 padx=int(12 * self.faktor), pady=int(6 * self.faktor), anchor="w").pack(side="left", fill="x", expand=True)
        self._text(s2, t["lesezeichen"], 11, LEISE, breite=560, pady=(6, 0))
        self.ok2 = tk.StringVar()
        self._text(s2, var=self.ok2, groesse=12, farbe=OK, art=("bold",), pady=(6, 0))

        s3 = self._schritt(r, 3, t["s3_titel"])
        self._text(s3, t["s3_text"], 12, LEISE, breite=560)
        self.ok3 = tk.StringVar()
        self._text(s3, var=self.ok3, groesse=12, farbe=OK, art=("bold",))

        fuss = tk.Frame(r, bg=GRUND)
        fuss.pack(fill="x", pady=(8, 0))
        links = tk.Frame(fuss, bg=GRUND)
        links.pack(side="left", fill="x", expand=True)
        self._text(links, t["ordner"].format(ordner=ordner), 11, TINTE, breite=420)
        self.stand = tk.StringVar(value=t["auflisten"])
        self._text(links, var=self.stand, groesse=11, farbe=LEISE)
        self._text(links, t["offen"] + "   " + t["version"].format(v=__version__), 10, "#6f6d68", pady=(4, 0))
        self._knopf(fuss, t["beenden"], self.beenden, haupt=False, groesse=12, side="right", anchor="s")
        self._knopf(fuss, t["aendern"], self._ordner_aendern, haupt=False, groesse=12, side="right", anchor="s", padx=(0, 8))
        self._nach_vorne()

    def _stand(self):
        r = self.raum
        if r:
            self.adresse.set(r.adresse.rstrip("/") + "/tv")
            s = r.bestand.katalog.stand
            gelistet, offen = s.get("gelistet") or 0, s.get("offen") or 0
            if s.get("phase") in ("startet", "listet Ordner auf"):
                self.stand.set(self.t["auflisten"] + (f"  ({gelistet})" if gelistet else ""))
            elif offen:
                self.stand.set(self.t["einlesen"].format(fertig=max(0, gelistet - offen), gesamt=gelistet))
            else:
                self.stand.set(self.t["bereit"].format(gesamt=gelistet))
            try:                                    # Häkchen, sobald Handy, Hauptbild und Spielleiter da sind
                rollen = [x.get("rolle") for x in list(r.sockets.values())]
                # einmal verbunden = das WLAN klappt; bleibt so, auch wenn das Handy später schlafen geht
                self.handy_war_da = getattr(self, "handy_war_da", False) or "handy" in rollen
                self.ok1.set(self.t["s1_ok"] if self.handy_war_da else "")
                self._firewall_zeigen(self.handy_war_da)
                self.ok2.set(self.t["s2_ok"] if "tv" in rollen else "")
                leiter = r._name(r._leiter())
                self.ok3.set(self.t["s3_ok"].format(name=leiter) if leiter else "")
            except Exception:
                pass
        self.fenster.after(1500, self._stand)

    def _firewall_zeigen(self, handy_da: bool):
        """Alle paar Sekunden im Hintergrund nachsehen; die Warnung bleibt, bis die Freigabe da ist."""
        import time
        if not handy_da and time.time() - self._fw_zeit > 4:
            self._fw_zeit = time.time()
            threading.Thread(target=lambda: setattr(self, "fw_stand", self.firewall()), daemon=True).start()
        warnen = not handy_da and self.fw_stand in ("blockiert", "fehlt")
        if warnen:
            self.fw_text.set(self.t["fw_blockiert"] if self.fw_stand == "blockiert" else self.t["fw_fehlt"])
            if not self.fw_rahmen.winfo_ismapped():
                self.fw_rahmen.pack(anchor="w", fill="x")
        elif self.fw_rahmen.winfo_ismapped():
            self.fw_rahmen.pack_forget()

    def _hier_oeffnen(self):
        webbrowser.open(f"http://localhost:{self.port}/tv")

    def _ordner_aendern(self):
        """Hauptansicht ausblenden, Ordnerwahl mit dem bisherigen Pfad zeigen (Server läuft weiter bis zur Wahl)."""
        if getattr(self, "_willkommen_rahmen", None):
            return
        self._haupt_rahmen.pack_forget()
        self._willkommen(wechsel=True)

    def _ebene_hoeher(self):
        p = Path(os.path.expanduser(self.pfad.get().strip().strip("'\"") or "."))
        self.pfad.set(str(p.parent))
        self.fehler.set("")

    def _wechsel_abbrechen(self):
        self._willkommen_rahmen.destroy()
        self._willkommen_rahmen = None
        self._haupt_rahmen.pack(fill="both", expand=True)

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


def neu_starten(port: int | None = None):
    os.environ.pop("PV_PORT", None)
    if port:
        os.environ["PV_NEUSTART_PORT"] = str(port)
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
