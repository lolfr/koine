"""Relais des intents cap: → Jarvis REST (req-resp). Pur/testable (pas de flask)."""
import os
import urllib.request
import urllib.error

from secrets_helper import load_secret

JARVIS_BASE = os.getenv("JARVIS_URL", "http://localhost:5078")   # assistant REST API
_ALLOWED_PREFIX = "pet/actions/"     # surface cap: autorisée (bornée)


def cap_relay(target: str) -> dict:
    """Relaie un cap:<target> en POST authentifié vers Jarvis. Retourne
    {ok, status?, error?, code?}. Garde-fou : seuls les targets pet/actions/ passent."""
    target = (target or "").strip("/")
    if not target.startswith(_ALLOWED_PREFIX):
        return {"ok": False, "error": "cap target non autorisé", "code": 400}
    tok = load_secret("JARVIS_API_KEY", default="")
    if not tok:
        return {"ok": False, "error": "JARVIS_API_KEY absent", "code": 500}
    req = urllib.request.Request(f"{JARVIS_BASE}/api/{target}", method="POST")
    req.add_header("X-API-Key", tok)
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            return {"ok": 200 <= r.status < 300, "status": r.status, "target": target}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "error": str(e)[:80]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:80], "code": 502}
