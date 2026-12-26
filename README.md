# Photovoting – Familien-Diaschau zum Mitbewerten

Der Fernseher zeigt Fotos und Videos aus den Ordnern eures NAS, alle in der Runde bewerten mit dem Handy
(wischen: schön / naja / Liebling). Aus den Bewertungen entstehen Lieblingslisten je Person.

Eigenständiges Projekt, getrennt von der Fotoanalyse. Ist die Fotoanalyse vorhanden, kann sie optional
angebunden werden (Gesichter für Ken-Burns, Bildklassen, vorhandene Vorschauen).

## Laptop-Fassung (Windows, Mac, Linux – ohne Docker)

Fertige Programmdateien hängen an jeder [Release](https://github.com/Palmstroemen/Photovoting/releases):
`Photovoting-Windows.zip` (eine `Photovoting.exe`), `Photovoting-macOS.zip` (`Photovoting.app`, Intel; läuft auf Apple-Chips über Rosetta),
`Photovoting-Linux.tar.gz`. Herunterladen, entpacken, doppelklicken:

1. Beim ersten Start den Fotoordner wählen – auf dem Rechner oder ein verbundenes NAS-Laufwerk.
2. Das Fenster zeigt die Adresse für den Fernseher (z. B. `http://192.168.1.20:8080/tv`); die Handys scannen den QR-Code.
3. Fenster offen lassen, solange ihr schaut; „Beenden“ stoppt alles.

Hinweise: Die Programme sind (noch) nicht signiert. Windows zeigt „Der Computer wurde durch Windows geschützt“ →
„Weitere Informationen“ → „Trotzdem ausführen“. macOS: beim ersten Mal Ctrl-Klick (Rechtsklick) auf die App → „Öffnen“ (Doppelklick bietet nur „OK“); die Firewall fragt dort nach dem Admin-Passwort. Fragt die
Firewall, „Private Netzwerke“ erlauben. Daten (Bewertungen, Zwischenspeicher) liegen im Benutzerordner:
Windows `%APPDATA%\Photovoting`, macOS `~/Library/Application Support/Photovoting`, Linux `~/.local/share/photovoting`.

Aus dem Quellcode: `python -m photovoting laptop` (braucht `aiohttp pillow pillow-heif segno imageio-ffmpeg` und Tk).
Gebaut wird mit PyInstaller (`paket/photovoting.spec`, Bauvorgang in `.github/workflows/`).

## Start mit Docker (NAS, Linux-Server)

```bash
cp .env.beispiel .env && chmod 600 .env   # NAS-Zugang und Ordner eintragen
docker compose up -d
```

- Fernseher: `http://<Rechner>:<PV_PORT>/tv`
- Handys: QR-Code am Fernseher scannen

## Aufbau

| Datei | Inhalt |
|---|---|
| `photovoting/katalog.py` | liest die Ordner selbst ein: Inhaltskennung, Aufnahmezeit, Kamera, Videodauer, EXIF-Miniatur |
| `photovoting/server.py` | Webserver, Ablauf (Spielleiter, Warteraum, Show, Auswertung), Bilder und Videos aufbereiten |
| `photovoting/analyse.py` | optionale Kopplung an die Fotoanalyse |
| `photovoting/rest.py` | Schreibschritt: aussortierte Bilder nach „~ Rest“ verschieben |
| `photovoting/umzug.py` | einmalige Übernahme der Daten aus der alten Diaschau der Fotoanalyse |
| `photovoting/web/` | Seiten für Fernseher und Handy, Favicon |
| `daten/photovoting.db` | Katalog, Bewertungen, Einstellungen, Drehung, Helligkeit, Aussortiert, Fortsetzen |
| `daten/cache/` | Miniaturen, kleine Vorschauen, Fernsehbilder, umgewandelte Videos |

## Katalog

- **Auflisten** aller Ordner (z. B. 71.000 Dateien in 31 s übers WLAN), danach **Lesen** neuer oder
  geänderter Dateien im Hintergrund, 8 parallel (knapp 600 Dateien pro Minute bei einem kleinen NAS).
- **Inhaltskennung:** blake2b über Dateigröße, die ersten 64 KB und die letzten 64 KB. Je Datei nur zwei
  Lesezugriffe (256 KB vom Anfang, 64 KB vom Ende). Übersteht Umbenennen und Verschieben; Bewertungen hängen daran.
- **Aufnahmezeit:** EXIF, sonst Video-Metadaten (ffprobe), sonst Datum im Dateinamen, sonst Dateidatum.
- **Miniatur:** das im EXIF eingebettete Vorschaubild (meist 160 × 120), richtig gedreht. Für Mosaike und als
  erste Vorschau. Die kleine Vorschau (720 px) entsteht beim ersten Anzeigen aus dem Original.
- Ordner, die gleich gezeigt werden, werden vorgezogen. Übersprungen: versteckte Dateien, `@eaDir`, `#recycle`,
  `#snapshot` und ähnliche Systemordner.
- Fehlen beim Auflisten mehr als 20 % der bekannten Dateien, wird nichts gelöscht (Freigabe nicht eingehängt?).

## Ohne Fotoanalyse

Alles läuft; es fehlen nur Verfeinerungen: Ken-Burns zielt auf einen Punkt nahe der Mitte statt auf Gesichter,
Screenshots und Dokumente werden nicht automatisch weggelassen (dafür gibt es „Aussortieren“), Mosaike nehmen
gleichmäßig verteilte Fotos.

## Einstellungen (Umgebungsvariablen, siehe `.env.beispiel`)

`NAS_IP`, `NAS_FREIGABE`, `NAS_BENUTZER`, `NAS_PASSWORT`, `PV_ORDNER` (gezeigte Ordner, mit `|` getrennt),
`PV_PORT`, `PV_ADRESSE` (Adresse im QR-Code), `PV_ANALYSE_PFAD` (optional, Datenordner der Fotoanalyse).

Die Bedienung steht weiter unten.

## Optional: Name im Heimnetz und Vollbild am Fernseher

- **Name statt IP-Adresse:** `werkzeuge/photovoting-name.service` kündigt den Server per mDNS/Bonjour als
  `photovoting.local` an (Avahi, Anleitung in der Datei). Mit `PV_PORT=80` lautet die Adresse dann
  `http://photovoting.local/tv`. Android versteht `.local` nur teilweise, deshalb zeigt der QR-Code die IP-Adresse.
- **Vollbild am HDMI-Ausgang** des Servers, ohne Desktop: `werkzeuge/diaschau-tv.service` (cage + Chromium im
  Kiosk-Modus, Anleitung in der Datei).
- Während einer Show erneuert der Server alle 20 s die Datei `daten/diaschau-aktiv`. Andere Dienste auf demselben
  Rechner können daran erkennen, dass gerade eine Show läuft, und rechenintensive Arbeit so lange anhalten.

## Bedienung am Handy (Spielleiter 👑)

Wer zuerst den QR-Code scannt und seinen Namen eingibt, ist Spielleiter. Er wählt den Ordner, startet die Show
und hat zusätzlich:
- **Blättern:** rechts tippen = weiter (2× = zehn weiter), links tippen = zurück (2× = zehn zurück, 3× = Anfang).
- **Drehen:** unten links bzw. rechts tippen dreht ein Foto um 90°, dauerhaft; das Original bleibt unverändert.
- **Noch zu bearbeiten 🔧:** oben in der Mitte tippen markiert ein Bild oder Video zum späteren Nacharbeiten am Rechner
  (nochmal tippen hebt es auf). Alle sehen das 🔧; abarbeiten lässt es sich später in der Nachlese.
  Gespeichert in der Tabelle `markiert`.
- **Helligkeit:** unten in der Mitte antippen und waagrecht wischen (Gammakurve), dauerhaft gespeichert.
- **Löschen vorschlagen:** nach unten wischen – wie alle anderen auch. Während der Show wird nichts aussortiert;
  entschieden wird später in Ruhe in der Nachlese.
- **Videos:** 10 s vor oder zurück, überspringen. Videos laufen sonst immer bis zum Ende.
- **Pause** (tippen und halten, für alle): am Fernseher groß der QR-Code zum Mitmachen; der Spielleiter hat dann
  „Einstellungen“ (Anzeigedauer, Ken-Burns-Stärke, anonym bewerten, am Ordnerende weiter, Quiz, Serien, Sprache)
  und „Notiz“. Alle können die Show in der Pause beenden.
- **Fortsetzen:** Die Stelle je Ordner wird gemerkt; beim nächsten Mal „Weiter bei 123 von 714“ oder von vorne.
- **Am Ordnerende weiter** (Standard an): nahtlos in den nächsten Ordner, mit Zwischenkarte.

## Gesten und Löschvorschläge

Im Warteraum zeigt der Fernseher unten eine animierte Kurzanleitung: sechs Mini-Handys führen nacheinander die
Gesten vor (→ schön, ↑ Liebling, ← naja, ↓ löschen?, tippen und halten = Pause, zwei Finger = zoomen).

**Wisch nach unten:** Alle, auch der Spielleiter, **schlagen Löschen vor** (gespeichert als Stimme −2, am Fernseher
fliegt 🗑, sofern nicht anonym). Während der Show wird nichts aussortiert – da sind Gäste da.
- Der Spielleiter sieht am Handy beim Bild, wer Löschen vorgeschlagen hat (im verdeckten Spiel erst nach dem Aufdecken).
- Am Ende der Show zeigt sein Handy nur eine Zusammenfassung („🗑 7 Löschwünsche · 🔧 3 zu bearbeiten“) und den
  Link zur **Nachlese**.
- Bei Videos gilt ein Vorschlag wie „naja“: Haben alle nach links oder unten gewischt, wird das Video übersprungen.

## Nachlese (am Tag danach, am Laptop oder Tablet)

`http://<server>/nachlese` – in Ruhe durchgehen, was beim Abend aufgefallen ist:
- **Listen:** 🗑 Löschwünsche (nach Anzahl sortiert, mit Namen), 🔧 zu bearbeiten, ♻ aussortiert, ❤ Lieblinge, ✏️ Notizen;
  eingrenzbar nach Abend, Person und Ordner/Datei.
- **Große Ansicht** mit Zoom (Klick ins Bild), allen Stimmen samt Namen und Zeit, Datum, Quelle, Ordner und Notiz.
- **Entscheiden:** 🗑 Löschen (Papierkorb des NAS), nach „~ Rest“, ✓ Behalten (der Wunsch ist erledigt, bis jemand
  erneut Löschen vorschlägt), 🔧 markieren/erledigt, drehen, Helligkeit, Notiz – jeweils mit „Rückgängig“.
- **Tasten:** ← → blättern, Entf löschen, R „~ Rest“, B behalten, M Markierung, Z zurückholen, Esc schließen.
- Wie bisher wird nichts sofort gelöscht: Aussortiertes verschiebt erst der Schreibschritt (`rest`), mit Protokoll
  und Rücknahme. Bis dahin lässt es sich in der Nachlese ansehen und zurückholen.
- Abgelehnte Löschwünsche stehen in der Tabelle `behalten`; Aktionen aus der Nachlese tragen den Namen „Nachlese“.

## Spielmodus „Familiengeschmack“

Der Spielleiter wählt im Warteraum am Handy den Modus: **🛋 Gemütlich** (wie bisher) oder **🏆 Familiengeschmack**.
Die Wahl bleibt für das nächste Mal gespeichert.

- **Verdeckt:** Am Fernseher erscheint beim Namen nur ✓, nicht was jemand gestimmt hat. Stimmen lassen sich bis
  zum Aufdecken ändern.
- **Aufdecken**, sobald alle gestimmt haben, die Zeit um ist, das Video endet oder der Spielleiter auf „weiter“
  tippt: Herzen und Tränen fliegen bei allen gleichzeitig, darüber die Punkte („+2“). Das Ergebnis steht 3,5 s,
  dann geht es weiter; ein zweites „weiter“ springt sofort. Danach ist die Stimme fest.
- **Punkte:** Jede Stimme bekommt so viele Punkte, wie andere gleich gestimmt haben; die schnellste Stimme mit
  mindestens einem Punkt +1 (⚡, gemessen am Server). Punkte gelten für den ganzen Abend, auch über Ordner hinweg.
- **Anzeige:** Punktestand in der Namensleiste am Fernseher und oben am Handy (🏆), am Handy nach dem Aufdecken
  groß „+N“. Am Ende Rangliste mit Medaillen und „Gleiche Wellenlänge“ (das Paar mit dem höchsten Anteil gleicher
  Stimmen, ab 3 gemeinsamen Bildern).
- Im Spielmodus werden Namen beim Aufdecken immer gezeigt, auch wenn „anonym“ eingestellt ist. Die Bewertungen
  selbst werden wie immer gespeichert.
- Test ohne echte Handys: `werkzeuge/spiel_test.py` (drei simulierte Spieler, nur gegen eine Test-Instanz mit
  Kopie der Datenbank).

## Quiz „Wann war das?“ (im Spielmodus Familiengeschmack)

- **Was:** Ein Foto aus einer ganz anderen Zeit des Archivs erscheint (nicht aus dem gerade laufenden Ordner, denn
  dort verraten Ordnername und Datum das Jahr). Datum, Ordnertitel, Quelle und Notiz sind verborgen. Alle stellen
  am Handy das Jahr ein (Schieberegler, − / +) und tippen „Tipp abgeben“; bis zur Auflösung änderbar.
- **Wann:** automatisch alle N Bilder (Einstellungen: aus / 5 / 10 / 20, Standard 10) oder jederzeit, wenn der
  Spielleiter auf „📅 Quiz: Wann war das?“ tippt. Danach geht es beim Bild weiter, bei dem das Quiz begann.
- **Auflösung**, sobald alle geraten haben oder nach 25 s (der Spielleiter kann mit „weiter“ sofort auflösen und
  mit einem zweiten „weiter“ das Quiz beenden): Datum groß am Fernseher, darunter der Ordner und alle Tipps.
- **Punkte** nach Abstand: genau 10, ±1 Jahr 7, ±2 5, ±3 3, ±4 2, ±5 1. Am Ende Titel „📅 Zeitreisender“.
- **Verlässliches Jahr:** Nur Fotos, deren Aufnahmejahr zum Jahr im Ordnerpfad passt (oder deren Pfad kein Jahr
  nennt); Ordner mit Spannen wie „1968 – 2017“ fallen weg. So kommen eingescannte Abzüge mit Scan-Datum nicht
  ins Quiz.
- Test ohne echte Handys: `werkzeuge/quiz_test.py` (nur gegen eine Test-Instanz mit Kopie der Datenbank).

## Serien-Duell „Welches behalten wir?“ (immer, in jedem Modus)

- **Serie:** aufeinanderfolgende Fotos im selben Ordner, je höchstens 10 s auseinander – auch von verschiedenen
  Geräten (zwei Leute fotografieren gleichzeitig die Bühne); längere Serien werden in Stücke zu höchstens 6 Bildern
  geteilt. Eine Serie ist ein einziger Show-Eintrag. Kein Schalter: sie kommt bei jeder erkannten Serie. (Ein
  Urlaubsordner mit 736 Fotos wird z. B. zu 268 Einträgen.)
- **Kein Duell:** Passt der Vergleich nicht (einer fotografierte den Berg, ein anderer gleichzeitig eine Person),
  tippt der Spielleiter „✕ Kein Duell“ – die Bilder kommen dann einzeln wie sonst.
- **Fernseher:** die Bilder nebeneinander, darunter „Bild 1 ❤️ 2 🗑 1“ (bei mehreren Geräten mit Quelle: „Bild 1 · Mia“) (im Spielmodus Familiengeschmack erst zum
  Ergebnis sichtbar); in der Namensleiste ✓ für alle, die „Fertig“ gedrückt haben.
- **Handy:** waagrecht durch die Serie wischen; nach oben bzw. „❤ behalten“ = Herz, nach unten bzw. „🗑 weg“ =
  weg (nochmal = zurücknehmen); „✓ Fertig“. Der Spielleiter kann mit „⏭ Auswerten“ früher auswerten.
- **Ergebnis**, sobald alle fertig sind, nach 10 s je Bild (mindestens 30 s) oder durch den Spielleiter:
  - Während der Show wird nichts aussortiert: Jedes „weg“ ist ein **Löschwunsch** dieser Person (gespeichert als
    Stimme −2, wie ein Wisch nach unten). Was alle als „weg“ markiert haben, zeigt das Ergebnis mit 🗑 an.
  - Das Bild mit den meisten Herzen bekommt die Krone 👑.
  - Bilder **ohne Herz** – nur wenn ein anderes Bild der Serie eines hat – je nach Einstellung „Serien-Duell:
    Bilder ohne Herz“: behalten, **Löschwunsch** (eingetragen als „Serien-Duell“), oder **Fragen** (Standard): Der
    Spielleiter tippt „behalten“ oder „Löschen vorschlagen“ (Wunsch unter seinem Namen); ohne Entscheidung nach 60 s
    bleiben sie.
  - Herzen werden auch als normale Bewertungen gespeichert und zählen für den „Besten Fotografen“.
  - Alle Löschwünsche aus Duellen stehen in der Zusammenfassung am Ende und in der Nachlese.
- **Löschen in der Nachlese:** Die Bilder verschwinden aus künftigen Shows und werden beim nächsten Schreibschritt
  `rest --ausfuehren` über das Netzlaufwerk gelöscht. Das NAS legt sie in seinen Papierkorb (`#recycle`, gleicher
  Pfad), dort sind sie wiederherstellbar, bis er geleert wird. Vorher prüft der Schritt mit einer kleinen Probedatei,
  dass der Papierkorb wirklich greift; sonst wird nicht gelöscht, sondern nach „~ Rest“ verschoben.
  `rest --rueckgaengig PROTOKOLL` holt Gelöschtes zurück, soweit das Konto im Papierkorb schreiben darf – sonst in
  DSM: File Station → photo → #recycle → Wiederherstellen.
- Test ohne echte Handys: `werkzeuge/serien_test.py`, `werkzeuge/serien_wunsch_test.py`; `werkzeuge/serien_finden.py` zeigt Ordner mit vielen Serien.

## Zoomen am Handy

Mit zwei Fingern auseinanderziehen vergrößert das Bild (bis 6×, in voller Auflösung), alle Teilnehmer können das.
Vergrößert verschiebt ein Finger das Bild statt abzustimmen; Doppeltippen oder das nächste Bild setzt zurück.
Solange jemand vergrößert, bleibt das Bild für alle stehen (am Fernseher 🔍 beim Namen), höchstens 60 s.

## Bester Fotograf

Am Ende jeder Show, in jedem Modus: Die Quelle („Handy Mia“, „Sony“ …) mit den meisten Herzen je gezeigtem Bild
(❤ = 1, Liebling = 3, Serien-Herzen zählen mit), wenn mindestens zwei Quellen je mindestens 5 Bilder hatten.

## Sprachen

- Alle Texte von Fernseher und Handy stehen in `photovoting/web/i18n/<sprache>.json` (derzeit `de`, `en`; gleiche
  Schlüssel, Mehrzahl als `{"one": …, "other": …}`, Platzhalter wie `{n}`). Der Server setzt beide Dateien beim
  Ausliefern in die Seite ein (`__TEXTE__`). Eine weitere Sprache = eine weitere Datei, ohne Programmänderung
  (in `SPRACHEN` in server.py und in der Auswahl der Seiten ergänzen).
- **Handy:** Sprache des Browsers, im Menü umschaltbar (Deutsch / English), gemerkt auf dem Gerät.
- **Fernseher:** Einstellung „Sprache am Fernseher“ (Spielleiter, Einstellungsseite).
- Datum und Monatsnamen formatiert der Browser (`Intl`); reine Monatsordner schickt der Server als „§2025-07“,
  die Seiten machen daraus „Juli 2025“ / „July 2025“. Namen, Ordner und Quellen werden nicht übersetzt.

## Notizen zu Bildern

In der Pause hat der Spielleiter den Knopf „✏️ Notiz“. Es öffnet sich ein Textfeld; diktiert wird über das
Mikrofon der Handy-Tastatur (oder getippt), Namen lassen sich vor dem Speichern korrigieren. Eine Notiz je Bild
(Tabelle `notizen`, Schlüssel ist die Inhaltskennung, übersteht Umbenennen); leer speichern löscht sie. Sie erscheint
sofort als Untertitel am Fernseher und unter dem Bild auf allen Handys, nicht gleichzeitig mit der Zwischenkarte.
Abschaltbar in den Einstellungen („Notizen anzeigen“). Zurückschreiben in Synology Photos folgt als eigener Baustein.

## Notizen in Synology Photos zurückschreiben (optional)

Mit `PV_FOTOAPP=synology` überträgt der Server Notizen in das Beschreibungsfeld von Synology Photos
(`photovoting/zurueckschreiben.py`): kurz nach jeder geänderten Notiz, beim Start und stündlich. Nur Dateien unter
`PV_FOTOAPP_BEREICH` (Standard `photo/Archiv`). Eine Beschreibung, die jemand in Synology Photos selbst eingetragen
hat, wird nie überschrieben (Konflikt); Leerzeichen und Kamera-Standardtexte zählen als leer. Gelöschte Notizen
leeren das Feld nur, wenn dort noch unser Text steht. Protokoll in der Tabelle `rueckschrieb`.
Das Konto `NAS_BENUTZER` braucht in DSM die App „Synology Photos“ und in Synology Photos die Rolle „Manager“ für
den gemeinsamen Bereich. Die Schnittstelle ist inoffiziell; ein anderer Baustein (z. B. Immich) lässt sich
neben `SynologyPhotos` ergänzen. Ohne Baustein bleiben Notizen nur in Photovoting.

## Neue Versionen

Beim ersten Mal fragt das Spielleiter-Handy „Nach neuen Versionen suchen?“ (auch in den Einstellungen umschaltbar).
Ist es an, holt der Server einmal am Tag `latest.json` von der Projektseite
(`https://palmstroemen.github.io/Photovoting/latest.json`, ein reiner Abruf, es wird nichts über euch übertragen).
Gibt es eine neuere Version, steht im Menü des Spielleiters „✨ Version X ist da“ mit „Was ist neu“, und in der Pause
ein kurzer Hinweis. Aktualisieren:

```bash
docker compose pull && docker compose up -d
```

Bewertungen und Einstellungen liegen in `daten/` und bleiben erhalten.

## Wunsch oder Fehler melden

Im Menü jedes Handys: „💬 Wunsch oder Fehler melden“ (🐞 Fehler, 💡 Wunsch, ❤️ Lob), Mail für eine Antwort freiwillig.
Bei Fehlern lassen sich technische Angaben anhängen (Version, System des Servers, Anzahl Fotos, Browser – nie Fotos,
Namen oder Ordner); vor dem Senden steht da, was mitgeht. Die Meldung kommt zuerst in den Postausgang
(Tabelle `feedback`) und geht dann an den Empfangsdienst (`feedback-dienst/`, ein Cloudflare Worker), der daraus
ein Ticket in einem privaten Repository macht. Das Handy zeigt die Ticketnummer; ohne Internet wird später gesendet.
Steht die Nummer in `tickets` einer installierten Version, zeigt das Handy „🎉 #42 in Version 0.2.0 dabei“.

## Veröffentlichen (für Entwickler)

1. Version in `photovoting/__init__.py` erhöhen und `neuigkeiten/X.Y.Z.json` anlegen (Datum, „Was ist neu“ de/en,
   erledigte Tickets als `{"42": "X.Y.Z"}`).
2. Versionsschild `vX.Y.Z` setzen und pushen. GitHub Actions (`.github/workflows/veroeffentlichen.yml`) baut das
   Docker-Image für Intel/AMD und ARM nach `ghcr.io/palmstroemen/photovoting`, legt die Release an und stellt die
   Projektseite mit `latest.json` auf GitHub Pages.

Für Tests: `PV_UPDATE_URL` und `PV_FEEDBACK_URL` zeigen auf eigene Adressen
(`werkzeuge/aussen_test.py`, `werkzeuge/feedback_attrappe.py`).

## Lizenz

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). Wer Photovoting verändert weitergibt oder als
Dienst im Netz anbietet, muss den veränderten Code ebenfalls unter dieser Lizenz offenlegen.
Beiträge sind willkommen.
