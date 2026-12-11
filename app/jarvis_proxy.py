"""Proxy authentifié hub → Jarvis chat. Pur/testable (pas de flask)."""
import json
import os
import urllib.request
import urllib.error

from secrets_helper import load_secret

JARVIS_BASE = os.getenv("JARVIS_URL", "http://localhost:5078")   # assistant REST API
_ALLOWED = {"chat", "chat/history"}     # surface autorisée (bornée)


def jarvis_chat(method: str, path: str, body: dict | None = None, query: str = "") -> dict:
    """Relaie vers Jarvis /api/pet/<path> (method POST|GET). Retourne le JSON de
    Jarvis en succès, sinon {ok:False, error, code (+status)}. Garde : path ∈ _ALLOWED."""
    if path not in _ALLOWED:
        return {"ok": False, "error": "chat path non autorisé", "code": 400}
    tok = load_secret("JARVIS_API_KEY", default="")
    if not tok:
        return {"ok": False, "error": "JARVIS_API_KEY absent", "code": 500}
    url = f"{JARVIS_BASE}/api/pet/{path}"
    if query:
        url += "?" + query
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-API-Key", tok)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:   # qwen peut être lent
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "error": str(e)[:80], "code": e.code}
    except Exception as e:
        return {"ok": False, "error": str(e)[:80], "code": 502}
