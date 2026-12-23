"""In der Diaschau aussortierte Bilder auf dem NAS in den Unterordner „~ Rest“ ihres Ordners verschieben –
oder, wenn im Serien-Duell „Löschen“ gewählt wurde, in den Papierkorb des NAS legen.

Wie Übernehmen und Umbenennen drei Schritte, jeder für sich gestartet (METHODEN.md, Abschnitt 5):

    planen        liest die aussortierten Inhalte und ihre Pfade aus daten/photovoting.db, schreibt
                  daten/rest/rest-plan.csv. Ändert nichts auf dem NAS.
    ausfuehren    verschiebt nach Plan innerhalb desselben Ordners nach „~ Rest“ (nie überschreiben), führt die
                  Datenbank nach und schreibt jede Datei ins Protokoll.
    rueckgaengig  holt die Dateien eines Protokolls zurück und entfernt dabei angelegte, wieder leere „~ Rest“-Ordner.

Regeln:
- nur unter photo/Archiv (nur dort darf geschrieben werden); BestOf und Aufführungen bleiben, wie sie sind;
- alle Kopien desselben Inhalts im Archiv werden verschoben, nicht nur die in der Show gezeigte;
- Dateien mit gleichem Namensstamm im selben Ordner gehören dazu (HEIC + MOV, MP4 + THM, JPG + AAE …);
- was schon in einem „~ Rest“ liegt, bleibt; gleiche Namen im Ziel bekommen „ (2)“, „ (3)“ … angehängt.

Löschen (Ziel „papierkorb“): Die Datei wird über das Netzlaufwerk gelöscht; ist der Papierkorb der Freigabe
eingeschaltet (Synology: #recycle), legt das NAS sie dort mit demselben Pfad ab, bis er geleert wird. Vor jedem Lauf
prüft ein Probelauf mit einer kleinen Testdatei, dass das wirklich so ist. Klappt die Probe nicht (kein
Papierkorb), wird nicht gelöscht, sondern wie sonst nach „~ Rest“ verschoben. Nie endgültig löschen.
"""

import csv
import os
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path, PurePosixPath

ARCHIV = "photo/Archiv/"
REST = "~ Rest"
FELDER = ["aktion", "von", "nach", "grund"]
PAPIERKORB = "#recycle"
PROT = ["zeit", "status", "von", "nach"]


def _aussortiert(daten: Path) -> dict[str, tuple[str, str, str]]:
    db = daten / "photovoting.db"
    if not db.exists():
        return {}
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        spalten = {r[1] for r in con.execute("PRAGMA table_info(aussortiert)")}
        ziel = "ziel" if "ziel" in spalten else "'rest'"
        return {sha: (person or "?", (zeit or "")[:10], z or "rest") for sha, person, zeit, z in
                con.execute(f"SELECT sha, person, zeit, {ziel} FROM aussortiert")}


def planen(daten: Path, quellen: Path) -> Path:
    weg = _aussortiert(daten)
    plan, ausserhalb = [], 0
    belegt: dict[str, set[str]] = {}        # Zielordner -> schon vergebene Namen
    with sqlite3.connect(f"file:{daten / 'photovoting.db'}?mode=ro", uri=True) as con:
        shas = list(weg)
        treffer = []
        for k in range(0, len(shas), 500):
            teil = shas[k:k + 500]
            treffer += con.execute(f"SELECT pfad, kennung FROM dateien WHERE kennung IN ({','.join('?' * len(teil))})",
                                   teil).fetchall()
    gesehen = set()
    for pfad, sha in sorted(treffer):
        if f"/{REST}/" in pfad:
            continue
        if not pfad.startswith(ARCHIV):
            ausserhalb += 1
            continue
        ordner, name = pfad.rsplit("/", 1)
        stamm = name.rsplit(".", 1)[0].lower()
        try:
            nachbarn = [n for n in os.listdir(quellen / ordner) if n.rsplit(".", 1)[0].lower() == stamm]
        except OSError:
            nachbarn = [name]
        ziel = f"{ordner}/{REST}"
        if ziel not in belegt:
            try:
                belegt[ziel] = {n.lower() for n in os.listdir(quellen / ziel)}
            except OSError:
                belegt[ziel] = set()
        person, zeit, wohin = weg[sha]
        for n in sorted(set(nachbarn) | {name}):
            von = f"{ordner}/{n}"
            if von in gesehen:
                continue
            gesehen.add(von)
            if wohin == "papierkorb":
                plan.append(dict(aktion="papierkorb", von=von, nach="photo/" + PAPIERKORB + von[len("photo"):],
                                 grund=f"gelöscht von {person} am {zeit}" if n == name else "gehört dazu"))
                continue
            neu, k = n, 2
            while neu.lower() in belegt[ziel]:
                teile = n.rsplit(".", 1)
                neu = f"{teile[0]} ({k})" + (f".{teile[1]}" if len(teile) > 1 else "")
                k += 1
            belegt[ziel].add(neu.lower())
            plan.append(dict(aktion="rest", von=von, nach=f"{ziel}/{neu}",
                             grund=f"aussortiert von {person} am {zeit}" if n == name else "gehört dazu"))
    datei = daten / "rest" / "rest-plan.csv"
    datei.parent.mkdir(exist_ok=True)
    with open(datei, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FELDER, delimiter=";")
        w.writeheader()
        w.writerows(plan)
    z = Counter(r["grund"].split(" von ")[0] for r in plan)
    pk = sum(1 for r in plan if r["aktion"] == "papierkorb")
    print(f"Plan: {len(plan) - pk} Dateien nach „{REST}“, {pk} in den Papierkorb "
          f"({', '.join(f'{k} {v}' for k, v in z.items())}), "
          f"{len({r['nach'].rsplit('/', 1)[0] for r in plan if r['aktion'] == 'rest'})} Zielordner; "
          f"{len(weg)} aussortierte Inhalte, {ausserhalb} Kopien außerhalb des Archivs bleiben -> {datei}")
    return datei


def ausfuehren(daten: Path, ziel: Path, plan_datei: Path) -> Path:
    """ziel: beschreibbar eingehängte Freigabe photo (Pfade im Plan beginnen mit photo/)."""
    plan = list(csv.DictReader(open(plan_datei, encoding="utf-8"), delimiter=";"))
    for r in plan:
        r.setdefault("aktion", "rest")
    prot = daten / "rest" / f"protokoll-{datetime.now():%Y-%m-%d-%H%M%S}-rest.csv"
    z, verschoben, geloescht = Counter(), [], []
    korb_ok = any(r["aktion"] == "papierkorb" for r in plan) and _papierkorb_probe(ziel, plan)
    if any(r["aktion"] == "papierkorb" for r in plan) and not korb_ok:
        print("Papierkorb der Freigabe nicht bestätigt – zu löschende Dateien gehen stattdessen nach „~ Rest“.")
        plan = [_nach_rest(ziel, r) if r["aktion"] == "papierkorb" else r for r in plan]
    with open(prot, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, PROT, delimiter=";")
        w.writeheader()
        for r in plan:
            a = ziel / PurePosixPath(r["von"]).relative_to("photo")
            n = ziel / PurePosixPath(r["nach"]).relative_to("photo")
            if r["aktion"] == "papierkorb":
                try:
                    if not a.exists():
                        status = "fehlt"
                    else:
                        os.remove(a)          # das NAS legt die Datei in den Papierkorb (#recycle, gleicher Pfad)
                        geloescht.append(r["von"])
                        status = "papierkorb" if n.exists() else "papierkorb_unbestaetigt"
                except OSError as e:
                    status = f"fehler: {e}"
                z[status.split(":")[0]] += 1
                w.writerow(dict(zeit=datetime.now().isoformat(timespec="seconds"), status=status, von=r["von"],
                                nach=r["nach"]))
                f.flush()
                continue
            try:
                if not a.exists():
                    status = "fehlt"
                elif n.exists():
                    status = "ziel_belegt"
                else:
                    if not n.parent.exists():
                        n.parent.mkdir()
                        w.writerow(dict(zeit=datetime.now().isoformat(timespec="seconds"), status="ordner_angelegt",
                                        von="", nach=r["nach"].rsplit("/", 1)[0]))
                    os.rename(a, n)
                    verschoben.append((r["nach"], r["von"]))
                    status = "verschoben"
            except OSError as e:
                status = f"fehler: {e}"
            z[status.split(":")[0]] += 1
            w.writerow(dict(zeit=datetime.now().isoformat(timespec="seconds"), status=status, von=r["von"],
                            nach=r["nach"]))
            f.flush()
    _db_nachfuehren(daten, verschoben)
    _db_entfernen(daten, geloescht)
    print(", ".join(f"{k}: {v}" for k, v in z.items()) or "nichts zu tun", f"-> Protokoll {prot}")
    return prot


def _papierkorb_probe(ziel: Path, plan: list[dict]) -> bool:
    """Kleine Testdatei im ersten betroffenen Archivordner anlegen und löschen; nur wenn sie danach im
    Papierkorb (#recycle, gleicher Pfad) auftaucht, wird wirklich gelöscht. Die Probe bleibt im Papierkorb liegen."""
    r = next(r for r in plan if r["aktion"] == "papierkorb")
    ordner = PurePosixPath(r["von"]).parent.relative_to("photo")
    name = f".photovoting-papierkorb-probe-{datetime.now():%Y%m%d%H%M%S}"
    probe = ziel / ordner / name
    try:
        probe.write_text("Photovoting: Probe, ob gelöschte Dateien im Papierkorb landen. Kann weg.\n")
        os.remove(probe)
    except OSError as e:
        print("Papierkorb-Probe fehlgeschlagen:", e)
        return False
    for _ in range(10):
        if (ziel / PAPIERKORB / ordner / name).exists():
            return True
        import time
        time.sleep(0.5)
    return False


def _nach_rest(ziel: Path, r: dict) -> dict:
    """Ersatz, wenn kein Papierkorb da ist: nach „~ Rest“ im selben Ordner (freien Namen suchen)."""
    ordner, name = r["von"].rsplit("/", 1)
    neu, k = name, 2
    while (ziel / PurePosixPath(f"{ordner}/{REST}/{neu}").relative_to("photo")).exists():
        teile = name.rsplit(".", 1)
        neu = f"{teile[0]} ({k})" + (f".{teile[1]}" if len(teile) > 1 else "")
        k += 1
    return dict(r, aktion="rest", nach=f"{ordner}/{REST}/{neu}", grund=r["grund"] + " (statt Papierkorb)")


def _db_entfernen(daten: Path, pfade: list[str]):
    """Gelöschte Dateien aus dem Katalog nehmen (der Katalog liest #recycle nicht)."""
    if not pfade:
        return
    for versuch in range(30):
        try:
            with sqlite3.connect(daten / "photovoting.db", timeout=60) as con:
                con.executemany("DELETE FROM dateien WHERE pfad = ?", [(p,) for p in pfade])
            return
        except sqlite3.OperationalError as e:
            print(f"Datenbank gesperrt ({e}), neuer Versuch …", flush=True)
            import time
            time.sleep(20)


def _db_nachfuehren(daten: Path, paare: list[tuple[str, str]]):
    """Pfade in photovoting.db nachziehen (neu, alt). Der Dauer- oder Szenen-Lauf kann die Datenbank kurz sperren,
    deshalb erst nach dem Verschieben, gesammelt und mit Wiederholungen."""
    if not paare:
        return
    for versuch in range(30):
        try:
            with sqlite3.connect(daten / "photovoting.db", timeout=60) as con:
                con.executemany("UPDATE dateien SET pfad = ? WHERE pfad = ?", paare)
            return
        except sqlite3.OperationalError as e:
            print(f"Datenbank gesperrt ({e}), neuer Versuch …", flush=True)
            import time
            time.sleep(20)
    raise RuntimeError("photovoting.db blieb gesperrt; Pfade stehen im Protokoll, Schritt später mit 'rest' wiederholen")


def rueckgaengig(daten: Path, ziel: Path, protokoll: Path):
    z, zurueck = Counter(), []
    zeilen = list(csv.DictReader(open(protokoll, encoding="utf-8"), delimiter=";"))
    korb = [r for r in zeilen if r["status"] in ("papierkorb", "papierkorb_unbestaetigt")]
    for r in korb:              # aus dem Papierkorb zurückholen, soweit das Konto dort schreiben darf
        a = ziel / PurePosixPath(r["von"]).relative_to("photo")
        n = ziel / PurePosixPath(r["nach"]).relative_to("photo")
        if a.exists():
            z["alter Platz belegt"] += 1
        elif not n.exists():
            z["nicht im Papierkorb"] += 1
        else:
            try:
                os.rename(n, a)
                z["aus Papierkorb zurück"] += 1
            except OSError:
                z["Papierkorb gesperrt"] += 1
    if z["Papierkorb gesperrt"] or z["nicht im Papierkorb"]:
        print("Nicht alles ließ sich aus dem Papierkorb zurückholen. In DSM: File Station -> photo -> #recycle, "
              "Dateien markieren -> Wiederherstellen. Danach findet sie der Katalog beim nächsten Einlesen.")
    for r in reversed(zeilen):
        if r["status"] != "verschoben":
            continue
        a = ziel / PurePosixPath(r["von"]).relative_to("photo")
        n = ziel / PurePosixPath(r["nach"]).relative_to("photo")
        if not n.exists():
            z["fehlt"] += 1
        elif a.exists():
            z["alter Platz belegt"] += 1
        else:
            os.rename(n, a)
            zurueck.append((r["von"], r["nach"]))
            z["zurück"] += 1
    for r in zeilen:
        if r["status"] == "ordner_angelegt":
            o = ziel / PurePosixPath(r["nach"]).relative_to("photo")
            try:
                o.rmdir()          # nur, wenn wieder leer
                z["Ordner entfernt"] += 1
            except OSError:
                pass
    _db_nachfuehren(daten, zurueck)
    print(", ".join(f"{k}: {v}" for k, v in z.items()))
