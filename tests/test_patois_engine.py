from patois import _resolve


def test_resolve_numeric_list_index():
    ns = {"data": {"entries": [{"title": "A"}, {"title": "B"}]}}
    assert _resolve("data.entries.0.title", ns) == "A"
    assert _resolve("data.entries.1.title", ns) == "B"


def test_resolve_numeric_index_out_of_range_is_none():
    ns = {"data": {"entries": [{"title": "A"}]}}
    assert _resolve("data.entries.9.title", ns) is None


def test_resolve_dict_path_still_works():
    ns = {"state": {"wifi": {"ssid": "MLN"}}}
    assert _resolve("state.wifi.ssid", ns) == "MLN"


import patois


_KB_PATOIS = {
    "object": "knowledge",
    "source": "self",
    "fetch": {"data": "http://x/api/entries", "ttl": 1800},
    "cards": [{
        "id": "self.kb.recent",
        "kind": "list",
        "title": "Nouveau dans la KB",
        "items_from": "data.entries",
        "item": {
            "id": "self.kb.{item.id}",
            "kind": "message",
            "title": "{item.title}",
            "detail": "{item.domains.0}",
        },
    }],
}


def test_items_from_unrolls_array(monkeypatch):
    payload = {"entries": [
        {"id": 285, "uuid": "u285", "title": "Transcrire", "domains": ["macOS"]},
        {"id": 284, "uuid": "u284", "title": "Spotlight", "domains": ["macOS", "UI"]},
    ]}
    monkeypatch.setattr(patois, "_get", lambda url, timeout=5, token=None, auth_header="X-API-Token": payload)

    cards = patois.compile_patois(_KB_PATOIS)

    assert len(cards) == 1
    card = cards[0]
    assert card["kind"] == "list"
    assert card["source"] == "self"
    assert len(card["items"]) == 2
    first = card["items"][0]
    assert first["id"] == "self.kb.285"
    assert first["kind"] == "message"
    assert first["source"] == "self"
    assert first["title"] == "Transcrire"
    assert first["detail"] == "macOS"


def test_items_from_empty_emits_no_card(monkeypatch):
    monkeypatch.setattr(patois, "_get", lambda url, timeout=5, token=None, auth_header="X-API-Token": {"entries": []})
    assert patois.compile_patois(_KB_PATOIS) == []


def test_fetch_passes_auth_token_header(monkeypatch):
    seen = {}

    def fake_get(url, timeout=5, token=None, auth_header="X-API-Token"):
        seen["token"] = token
        return {"entries": [{"id": 1, "uuid": "u1", "title": "x", "domains": ["d"]}]}

    monkeypatch.setattr(patois, "_get", fake_get)
    monkeypatch.setattr(patois, "load_secret",
                        lambda name: "SECRET123" if name == "KNOWLEDGE_API_TOKEN" else None)

    p = dict(_KB_PATOIS)
    p["fetch"] = {"data": "http://x/api/entries",
                  "auth_token": "KNOWLEDGE_API_TOKEN", "ttl": 1800}

    patois.compile_patois(p)
    assert seen["token"] == "SECRET123"


def test_fetch_uses_custom_auth_header(monkeypatch):
    seen = {}
    def fake_get(url, timeout=5, token=None, auth_header="X-API-Token"):
        seen["token"] = token; seen["header"] = auth_header
        return {"top": [{"id": 1, "title": "x"}]}
    monkeypatch.setattr(patois, "_get", fake_get)
    monkeypatch.setattr(patois, "load_secret",
                        lambda name: "K" if name == "JARVIS_API_KEY" else None)
    p = {"object": "j", "source": "ai",
         "fetch": {"data": "http://x", "auth_token": "JARVIS_API_KEY",
                   "auth_header": "X-API-Key", "ttl": 60},
         "cards": [{"id": "ai.j.s", "kind": "list", "title": "T", "items_from": "data.top",
                    "item": {"id": "ai.j.{item.id}", "kind": "message", "title": "{item.title}"}}]}
    patois.compile_patois(p)
    assert seen["token"] == "K"
    assert seen["header"] == "X-API-Key"


def test_fetch_default_auth_header_is_x_api_token(monkeypatch):
    seen = {}
    def fake_get(url, timeout=5, token=None, auth_header="X-API-Token"):
        seen["header"] = auth_header
        return {"entries": [{"id": 1, "title": "x", "domains": ["d"]}]}
    monkeypatch.setattr(patois, "_get", fake_get)
    monkeypatch.setattr(patois, "load_secret", lambda name: "T")
    p = {"object": "k", "source": "self",
         "fetch": {"data": "http://x", "auth_token": "KNOWLEDGE_API_TOKEN", "ttl": 60},
         "cards": [{"id": "self.k", "kind": "list", "title": "T", "items_from": "data.entries",
                    "item": {"id": "k.{item.id}", "kind": "message", "title": "{item.title}"}}]}
    patois.compile_patois(p)
    assert seen["header"] == "X-API-Token"
