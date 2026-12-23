"""Nachgestellter Empfangsdienst für Tests: nimmt POST /feedback an, merkt die Meldung, antwortet {"nummer": 42}."""
import json
from aiohttp import web

async def feedback(request):
    d = await request.json()
    print("ERHALTEN:", request.headers.get("User-Agent"), json.dumps(d, ensure_ascii=False), flush=True)
    return web.json_response({"nummer": 42}, status=201)

app = web.Application()
app.router.add_post("/feedback", feedback)
web.run_app(app, port=8732)
