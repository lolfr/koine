"""Garde des routes qui AGISSENT (14/11/2026) : /api/intent, /api/jarvis/*.
Aucun réseau : webauthn, Jarvis et le broker sont simulés."""
import io
import urllib.error

import pytest
import yaml

import garde
import vue


class _Rep:
    def __init__(self, status=200, headers=None):
        self.status, self.headers = status, headers or {}
    def __enter__(self): return self
    def __exit__(self, *a): return False


def _forward_auth(monkeypatch, uid=None, statut=200, compteur=None):
    """Simule webauthn /forward-auth : 200 + X-Auth-User si le cookie est « bon », sinon 302."""
    def ouvrir(req, timeout=4):
        if compteur is not None:
            compteur.append(req.full_url)
        assert req.get_header("X-forwarded-host") == "hub.example.com"
        if uid and req.get_header("Cookie") == "mln_sso=bon":
            return _Rep(statut, {"X-Auth-User": uid})
        raise urllib.error.HTTPError(req.full_url, 302, "Found", {}, io.BytesIO(b""))
    monkeypatch.setattr(garde._ouvreur, "open", ouvrir)
    garde._cache.clear()


# ── session ─────────────────────────────────────────────────────────────────

def test_session_verifiee_et_cache(monkeypatch):
    appels = []
    _forward_auth(monkeypatch, uid="alice", compteur=appels)
    assert garde.session_sso("bon") == "alice"
    assert garde.session_sso("bon") == "alice"
    assert len(appels) == 1                                 # cache positif


def test_session_invalide_redirection_non_suivie(monkeypatch):
    _forward_auth(monkeypatch, uid="alice")
    assert garde.session_sso("mauvais") is None             # 302 → refus, pas la page de login
    assert garde.session_sso(None) is None


def test_webauthn_injoignable_refuse(monkeypatch):
    def ko(req, timeout=4):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(garde._ouvreur, "open", ko)
    garde._cache.clear()
    assert garde.session_sso("bon") is None


def test_acteurs_vide_personne(monkeypatch):
    _forward_auth(monkeypatch, uid="alice")
    monkeypatch.setenv("KOINE_ACTEURS", "")
    assert garde.acteur_verifie("bon") is None
    monkeypatch.setenv("KOINE_ACTEURS", "alice")
    assert garde.acteur_verifie("bon") == "alice"
    _forward_auth(monkeypatch, uid="bob")
    assert garde.acteur_verifie("bon") is None               # session valide, pas acteur


# ── routes ──────────────────────────────────────────────────────────────────

@pytest.fixture
def hub(monkeypatch, tmp_path):
    import app as hub
    (tmp_path / "vue.yaml").write_text(yaml.safe_dump({
        "surfaces": {"salon": {"jeton": "JETON_SALON"}},
        "services": {"board": {"jeton": "JETON_BOARD", "agit_pour": "alice", "peut": ["intent", "jarvis"]},
                     "lecteur": {"jeton": "JETON_LECTEUR", "agit_pour": "alice", "peut": ["intent"]},
                     "autre": {"jeton": "JETON_AUTRE", "agit_pour": "bob", "peut": ["jarvis"]}}}))
    monkeypatch.setattr(vue, "VUE_PATH", tmp_path / "vue.yaml")
    jetons = {"JETON_SALON": "s3cret", "JETON_BOARD": "b0ard", "JETON_LECTEUR": "l3cteur",
              "JETON_AUTRE": "autr3"}
    monkeypatch.setattr(hub, "load_secret", lambda n, **k: jetons.get(n, k.get("default", "")))
    monkeypatch.setenv("KOINE_ACTEURS", "alice")
    _forward_auth(monkeypatch, uid="alice")
    publies = []
    import paho.mqtt.publish as publish
    monkeypatch.setattr(publish, "single", lambda topic, **k: publies.append(topic))
    import jarvis_proxy
    monkeypatch.setattr(jarvis_proxy, "jarvis_chat",
                        lambda m, p, body=None, query="": {"reply_fr": "ok", "turns": []})
    c = hub.app.test_client()
    c.publies = publies
    return c


def test_chat_sans_session_refuse(hub):
    r = hub.post("/api/jarvis/chat", json={"text": "allume tout"})
    assert r.status_code == 401 and r.mimetype == "application/problem+json"
    assert hub.get("/api/jarvis/chat/history").status_code == 401


def test_chat_x_auth_user_forge_ne_vaut_rien(hub):
    r = hub.post("/api/jarvis/chat", json={"text": "x"}, headers={"X-Auth-User": "alice"})
    assert r.status_code == 401


def test_chat_avec_session_acteur(hub):
    hub.set_cookie("mln_sso", "bon")
    assert hub.post("/api/jarvis/chat", json={"text": "salut"}).status_code == 200
    assert hub.get("/api/jarvis/chat/history").status_code == 200


def test_intent_sans_rien_refuse(hub):
    r = hub.post("/api/intent", json={"intent": "mqtt:syncbox/power/on"})
    assert r.status_code == 401 and hub.publies == []


def test_intent_dismiss_reste_local(hub):
    assert hub.post("/api/intent", json={"intent": "dismiss"}).status_code == 200


def test_surface_mqtt_seulement(hub):
    h = {"Authorization": "Bearer s3cret"}
    assert hub.post("/api/intent", json={"intent": "mqtt:syncbox/power/on"}, headers=h).get_json()["ok"]
    assert hub.publies == ["syncbox/power/on"]
    r = hub.post("/api/intent", json={"intent": "qr:42/oui"}, headers=h)
    assert r.status_code == 403
    assert hub.post("/api/intent", json={"intent": "cap:pet/actions/1/resolve"}, headers=h).status_code == 403
    assert hub.post("/api/intent", json={"intent": "mqtt:x"},
                    headers={"Authorization": "Bearer faux"}).status_code == 401


def test_jeton_de_service_agit_pour_sa_personne(hub, monkeypatch):
    h = {"Authorization": "Bearer b0ard"}
    assert hub.post("/api/jarvis/chat", json={"text": "salut"}, headers=h).status_code == 200
    assert hub.get("/api/jarvis/chat/history", headers=h).status_code == 200
    import intent_relay
    monkeypatch.setattr(intent_relay, "cap_relay", lambda t: {"ok": True, "code": 200})
    assert hub.post("/api/intent", json={"intent": "cap:pet/actions/1/resolve"}, headers=h).status_code == 200


def test_jeton_de_service_borne_a_ses_capacites(hub):
    r = hub.post("/api/jarvis/chat", json={"text": "x"}, headers={"Authorization": "Bearer l3cteur"})
    assert r.status_code == 401                              # `peut: [intent]` seulement


def test_jeton_de_service_pour_un_non_acteur(hub):
    r = hub.post("/api/jarvis/chat", json={"text": "x"}, headers={"Authorization": "Bearer autr3"})
    assert r.status_code == 401                              # agit_pour bob ∉ KOINE_ACTEURS


def test_jeton_de_surface_n_est_pas_un_service(hub):
    r = hub.post("/api/jarvis/chat", json={"text": "x"}, headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 401


def test_mandala_retire(hub):
    assert hub.get("/api/portrait").status_code == 404
    from patois import load_patois
    assert not any(p.get("portrait") for p in load_patois())
    assert b"mln-mandala" not in hub.get("/").data


def test_acteur_peut_tout(hub, monkeypatch):
    hub.set_cookie("mln_sso", "bon")
    import intent_relay
    monkeypatch.setattr(intent_relay, "cap_relay", lambda t: {"ok": True, "code": 200})
    assert hub.post("/api/intent", json={"intent": "mqtt:syncbox/mode/video"}).status_code == 200
    assert hub.post("/api/intent", json={"intent": "cap:pet/actions/1/resolve"}).status_code == 200
