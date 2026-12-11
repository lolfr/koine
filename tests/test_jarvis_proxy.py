import json
import jarvis_proxy


class _Resp:
    def __init__(self, payload): self._p = json.dumps(payload).encode()
    def read(self): return self._p
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_chat_post_hits_jarvis_with_key(monkeypatch):
    seen = {}
    def fake_urlopen(req, timeout=30):
        seen["url"] = req.full_url
        seen["method"] = req.get_method()
        seen["key"] = req.get_header("X-api-key")
        seen["body"] = req.data
        return _Resp({"reply_fr": "salut", "intent": "none"})
    monkeypatch.setattr(jarvis_proxy.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(jarvis_proxy, "load_secret", lambda n, default="": "K")

    res = jarvis_proxy.jarvis_chat("POST", "chat", body={"session_id": "s", "text": "hi"})

    assert res["reply_fr"] == "salut"
    assert seen["url"] == "http://localhost:5078/api/pet/chat"
    assert seen["method"] == "POST"
    assert seen["key"] == "K"
    assert json.loads(seen["body"]) == {"session_id": "s", "text": "hi"}


def test_history_get_builds_query(monkeypatch):
    seen = {}
    def fake_urlopen(req, timeout=30):
        seen["url"] = req.full_url; seen["method"] = req.get_method()
        return _Resp({"turns": [{"role": "user", "content": "hi", "ts": "t"}]})
    monkeypatch.setattr(jarvis_proxy.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(jarvis_proxy, "load_secret", lambda n, default="": "K")

    res = jarvis_proxy.jarvis_chat("GET", "chat/history", query="session_id=s&limit=20")
    assert "turns" in res
    assert seen["url"] == "http://localhost:5078/api/pet/chat/history?session_id=s&limit=20"
    assert seen["method"] == "GET"


def test_rejects_unallowed_path(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(jarvis_proxy.urllib.request, "urlopen",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    res = jarvis_proxy.jarvis_chat("POST", "actions/9/resolve", body={})
    assert res["ok"] is False and res["code"] == 400 and called["n"] == 0


def test_missing_key(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(jarvis_proxy.urllib.request, "urlopen",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    monkeypatch.setattr(jarvis_proxy, "load_secret", lambda n, default="": "")
    res = jarvis_proxy.jarvis_chat("POST", "chat", body={"text": "x"})
    assert res["ok"] is False and res["code"] == 500
    assert called["n"] == 0


def test_httperror_maps_status(monkeypatch):
    import urllib.error
    def boom(req, timeout=30):
        raise urllib.error.HTTPError(req.full_url, 502, "Bad", {}, None)
    monkeypatch.setattr(jarvis_proxy.urllib.request, "urlopen", boom)
    monkeypatch.setattr(jarvis_proxy, "load_secret", lambda n, default="": "K")
    res = jarvis_proxy.jarvis_chat("POST", "chat", body={"text": "x"})
    assert res["ok"] is False and res["status"] == 502
