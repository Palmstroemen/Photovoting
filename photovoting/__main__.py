"""Start: python -m photovoting [server | laptop | einlesen | umzug | rest | zurueckschreiben]

    server     Katalog im Hintergrund + Webserver (Standard)
    laptop     Laptop-Fassung: Fenster mit Ordnerwahl, Server im Hintergrund (Standard der fertigen Programmdatei)
    selbsttest Laptop-Fassung ohne Fenster prüfen (Ergebnis in selbsttest.txt)
    einlesen   nur den Katalog einmal durchlaufen lassen (Test, Erstbefüllung)
    umzug      Bewertungen usw. aus einer alten diaschau.db (Fotoanalyse) auf die neue Kennung übernehmen
    rest       aussortierte Bilder nach „~ Rest“ verschieben (Plan; --ausfuehren, --rueckgaengig PROTOKOLL)
    zurueckschreiben  Notizen einmal in die Foto-App übertragen (sonst macht das der Server selbst)

Einstellungen über Umgebungsvariablen (siehe .env.beispiel):
    PV_DATEN    Datenordner (Datenbank, Zwischenspeicher)          Standard /daten
    PV_QUELLEN  Wurzel, unter der die Fotofreigaben hängen          Standard /quellen
    PV_ORDNER   gezeigte Ordner relativ zu PV_QUELLEN, mit | getrennt, z. B. photo/Archiv|photo/BestOf
    PV_PORT     Port des Webservers                                 Standard 8080
    PV_ADRESSE  Adresse im QR-Code (sonst automatisch)
    PV_ANALYSE  optional: Datenordner der Fotoanalyse (fotos.db, vorschau) für Gesichter und Bildklassen
    PV_ZIEL     beschreibbar eingehängte Freigabe für „rest“        Standard /ziel/photo
    PV_FOTOAPP  optional: Notizen in eine Foto-App zurückschreiben, derzeit „synology“ (Synology Photos)
    PV_FOTOAPP_BEREICH  nur Dateien darunter, mit | getrennt         Standard photo/Archiv
"""
import argparse
import os
import sys
import time
from pathlib import Path


def main():
    if getattr(sys, "frozen", False) and len(sys.argv) == 1:   # fertige Programmdatei (Windows, Mac): Laptop-Fassung
        from .laptop import main as laptop
        return laptop()
    p = argparse.ArgumentParser(prog="photovoting")
    p.add_argument("befehl", nargs="?", default="server",
                   choices=["server", "laptop", "selbsttest", "einlesen", "umzug", "rest", "zurueckschreiben"])
    p.add_argument("--alt", type=Path, help="umzug: alte diaschau.db")
    p.add_argument("--analyse", type=Path, help="umzug: Datenordner der Fotoanalyse (fotos.db)")
    p.add_argument("--ausfuehren", action="store_true")
    p.add_argument("--rueckgaengig", type=Path)
    a = p.parse_args()
    if a.befehl == "laptop":
        from .laptop import main as laptop
        return laptop()
    if a.befehl == "selbsttest":
        from .laptop import selbsttest
        sys.exit(selbsttest())
    daten = Path(os.environ.get("PV_DATEN", "/daten"))
    quellen = Path(os.environ.get("PV_QUELLEN", "/quellen"))
    wurzeln = [w.strip("/") for w in os.environ.get("PV_ORDNER", "").split("|") if w.strip()]
    if not wurzeln:
        wurzeln = sorted(e.name for e in quellen.iterdir() if e.is_dir())
    daten.mkdir(parents=True, exist_ok=True)

    if a.befehl == "einlesen":
        from .katalog import Katalog
        k = Katalog(daten, quellen, wurzeln)
        t = time.time()
        k._auflisten()
        print(f"aufgelistet in {time.time() - t:.0f} s", flush=True)
        k._lesen()
        print(f"fertig in {time.time() - t:.0f} s: {k.stand}", flush=True)
    elif a.befehl == "umzug":
        from .umzug import umziehen
        umziehen(daten, a.alt, a.analyse)
    elif a.befehl == "rest":
        from . import rest
        ziel = Path(os.environ.get("PV_ZIEL", "/ziel/photo"))   # die beschreibbar eingehängte Freigabe selbst
        if a.rueckgaengig:
            rest.rueckgaengig(daten, ziel, a.rueckgaengig)
        else:
            plan = rest.planen(daten, quellen)
            if a.ausfuehren:
                rest.ausfuehren(daten, ziel, plan)
    elif a.befehl == "zurueckschreiben":
        from .zurueckschreiben import Rueckschreiber, baustein
        app = baustein()
        if not app:
            print("PV_FOTOAPP ist nicht gesetzt – nichts zu tun.")
        else:
            Rueckschreiber(daten, app).abgleichen()
    else:
        from .server import starten
        starten(daten, quellen, wurzeln)


if __name__ == "__main__":
    main()
