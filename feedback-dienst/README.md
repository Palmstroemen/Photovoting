# Empfangsdienst für Feedback

Kleiner Cloudflare Worker: nimmt Meldungen („Wunsch oder Fehler melden“) der Photovoting-Server an und legt daraus
ein Ticket in einem **privaten** GitHub-Repository an. Die App bekommt die Ticketnummer zurück.

Einrichten (einmalig):
1. Privates Repository anlegen, z. B. `Photovoting-Feedback`, mit Labels `fehler`, `wunsch`, `lob`, `aus-der-app`.
2. Fine-grained Token: nur dieses Repository, Recht „Issues: Read and write“.
3. Kostenloses Cloudflare-Konto, dann in diesem Ordner:
   `npx wrangler deploy` und `npx wrangler secret put GITHUB_TOKEN`
4. Die angezeigte Adresse plus `/feedback` als `FEEDBACK_URL` in `photovoting/aussen.py` eintragen (derzeit `https://photovoting-feedback.photovoting.workers.dev/feedback`)
   (oder je Installation `PV_FEEDBACK_URL`).

Schutz: nur Anfragen mit User-Agent `Photovoting/…`, höchstens 20 KB, je IP 5 Meldungen pro Minute.
Gespeichert wird nichts im Worker selbst; die Meldung steht nur im privaten Repository.
