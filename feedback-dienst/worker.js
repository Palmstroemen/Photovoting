// Empfangsdienst für Feedback aus Photovoting (Cloudflare Worker).
// Nimmt Meldungen der Photovoting-Server an und legt daraus ein Ticket (GitHub-Issue) in einem PRIVATEN
// Repository an. Antwort: {"nummer": <Ticketnummer>}.
//
// Einstellungen (wrangler.toml bzw. Secrets):
//   GITHUB_REPO   z. B. "Palmstroemen/Photovoting-Feedback" (privat!)
//   GITHUB_TOKEN  Secret: Fine-grained Token, nur dieses Repository, Recht „Issues: Read and write“
//   BEGRENZUNG    optional: Rate-Limit-Bindung (je IP 5 Meldungen pro Minute)

const ARTEN = { fehler: "🐞 Fehler", wunsch: "💡 Wunsch", lob: "❤️ Lob" };
const LABEL = { fehler: "fehler", wunsch: "wunsch", lob: "lob" };

function antwort(status, daten) {
  return new Response(JSON.stringify(daten), { status, headers: { "content-type": "application/json; charset=utf-8" } });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "POST" || url.pathname !== "/feedback") return antwort(404, { fehler: "unbekannt" });
    if (!(request.headers.get("user-agent") || "").startsWith("Photovoting/")) return antwort(403, { fehler: "nur Photovoting" });
    if (env.BEGRENZUNG) {
      const { success } = await env.BEGRENZUNG.limit({ key: request.headers.get("cf-connecting-ip") || "?" });
      if (!success) return antwort(429, { fehler: "zu viele Meldungen" });
    }
    if (Number(request.headers.get("content-length") || 0) > 20000) return antwort(413, { fehler: "zu groß" });
    let m;
    try { m = await request.json(); } catch (e) { return antwort(400, { fehler: "kein JSON" }); }
    const art = String(m.art || ""), text = String(m.text || "").trim().slice(0, 4000);
    const mail = String(m.mail || "").trim().slice(0, 200), version = String(m.version || "?").slice(0, 20);
    if (!ARTEN[art] || text.length < 3) return antwort(400, { fehler: "Art oder Text fehlt" });
    if (mail && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(mail)) return antwort(400, { fehler: "Mail ungültig" });

    const titel = `${ARTEN[art]}: ${text.split("\n")[0].slice(0, 70)}${text.length > 70 ? " …" : ""}`;
    let koerper = `${text}\n\n---\n**Version:** ${version}`;
    if (mail) koerper += `\n**Antwort an:** ${mail}`;
    if (m.technik && typeof m.technik === "object") {
      koerper += "\n\n<details><summary>Technische Angaben</summary>\n\n```json\n" +
        JSON.stringify(m.technik, null, 2).slice(0, 3000) + "\n```\n</details>";
    }
    const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/issues`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${env.GITHUB_TOKEN}`, accept: "application/vnd.github+json",
        "user-agent": "photovoting-feedback", "x-github-api-version": "2022-11-28",
      },
      body: JSON.stringify({ title: titel, body: koerper, labels: [LABEL[art], "aus-der-app"] }),
    });
    if (!r.ok) return antwort(502, { fehler: `GitHub ${r.status}` });
    const issue = await r.json();
    return antwort(201, { nummer: issue.number });
  },
};
