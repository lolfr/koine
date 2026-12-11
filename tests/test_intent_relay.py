import intent_relay


class _Resp:
    def __init__(self, status): self.status = status
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_cap_relay_posts_to_jarvis_with_key(monkeypatch):
    seen = {}
    def fake_urlopen(req, timeout=6):
        seen["url"] = req.full_url
        seen["method"] = req.get_method()
        seen["key"] = req.get_header("X-api-key")   # urllib normalise la casse
        return _Resp(200)
    monkeypatch.setattr(intent_relay.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(intent_relay, "load_secret", lambda name, default="": "K" if name == "JARVIS_API_KEY" else default)

    res = intent_relay.cap_relay("pet/actions/250/resolve")

    assert res["ok"] is True
    assert seen["url"] == "http://localhost:5078/api/pet/actions/250/resolve"
    assert seen["method"] == "POST"
    assert seen["key"] == "K"


def test_cap_relay_rejects_unallowed_target(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(intent_relay.urllib.request, "urlopen",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    res = intent_relay.cap_relay("autre/chose")
    assert res["ok"] is False and res["code"] == 400
    assert called["n"] == 0          # aucun POST relayé


def test_cap_relay_non_2xx_is_not_ok(monkeypatch):
    import urllib.error
    def boom(req, timeout=6):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(intent_relay.urllib.request, "urlopen", boom)
    monkeypatch.setattr(intent_relay, "load_secret", lambda name, default="": "K")
    res = intent_relay.cap_relay("pet/actions/9/resolve")
    assert res["ok"] is False and res["status"] == 404


def test_cap_relay_missing_key_does_not_post(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(intent_relay.urllib.request, "urlopen",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    monkeypatch.setattr(intent_relay, "load_secret", lambda name, default="": "")
    res = intent_relay.cap_relay("pet/actions/9/resolve")
    assert res["ok"] is False and res["code"] == 500
    assert called["n"] == 0
