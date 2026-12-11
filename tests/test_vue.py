"""Vue par surface (14/11/2026) : filtrage par portée, niveau d'une surface, route authentifiée.
Aucun réseau : MQTT, Cœos et la collecte des cartes sont injectés."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

import vue
from patois import compile_patois, load_patois
from validate import validate_stream

RACINE = Path(__file__).resolve().parent.parent
GRAMMAR = yaml.safe_load((RACINE / "spec" / "mln-card.grammar.yaml").read_text(encoding="utf-8"))

SUJETS = {
    "alice": {"nom": "Alice", "role": "occupant", "niveau_max": 3, "connu_de": ["coeos", "viveka"]},
    "bob": {"nom": "Bob", "role": "occupant", "niveau_max": 3, "connu_de": ["coeos"]},
    "guest": {"nom": "Invité", "role": "invite", "niveau_max": 1, "connu_de": ["coeos"]},
    "lionel": {"nom": "Lionel", "role": "proche", "niveau_max": 1, "connu_de": ["webauthn"]},
}

CARTES = [
    {"id": "external.weather", "source": "external", "kind": "status", "title": "Météo", "portee": "public"},
    {"id": "self.agenda", "source": "self", "kind": "message", "title": "Agenda L", "portee": "perso", "pour": "alice"},
    {"id": "self.agenda.m", "source": "self", "kind": "message", "title": "Agenda M", "portee": "perso", "pour": "bob"},
    {"id": "ai.messages", "source": "ai", "kind": "message", "title": "Messages L", "portee": "prive", "pour": "alice"},
    {"id": "self.orpheline", "source": "self", "kind": "message", "title": "Sans portée"},
    {"id": "self.perso.sans.pour", "source": "self", "kind": "message", "title": "x", "portee": "perso"},
]


def ids(cards):
    return [c["id"] for c in cards]


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── filtrage ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("niveau,sujet,attendu", [
    (0, None, []),
    (1, None, ["external.weather"]),
    (2, "alice", ["external.weather", "self.agenda"]),
    (2, "bob", ["external.weather", "self.agenda.m"]),
    (3, "alice", ["external.weather", "self.agenda", "ai.messages"]),
    (3, None, ["external.weather"]),               # niveau sans sujet : jamais de personnel
])
def test_filtrer_matrice(niveau, sujet, attendu):
    assert ids(vue.filtrer(CARTES, niveau, sujet)) == attendu


def test_filtrer_retire_les_champs_de_classement():
    for c in vue.filtrer(CARTES, 3, "alice"):
        assert "portee" not in c and "pour" not in c


def test_classer_prefixe_le_plus_long_et_ne_surcharge_pas():
    regles = {"infra.": {"portee": "perso", "pour": "alice"}, "infra.public.": {"portee": "public"}}
    cards = [{"id": "infra.services.ok"}, {"id": "infra.public.x"}, {"id": "infra.y", "portee": "prive"},
             {"id": "autre.z"}]
    out = {c["id"]: c for c in vue.classer(cards, regles)}
    assert out["infra.services.ok"]["portee"] == "perso" and out["infra.services.ok"]["pour"] == "alice"
    assert out["infra.public.x"]["portee"] == "public" and "pour" not in out["infra.public.x"]
    assert out["infra.y"]["portee"] == "prive"            # la carte garde la sienne
    assert "portee" not in out["autre.z"]                  # non classée → invisible (fail-closed)


# ── niveau ──────────────────────────────────────────────────────────────────

def test_message_argos_frais_perime_invalide():
    now = time.time()
    frais = {"niveau": 3, "sujet": "alice", "ts": iso(now - 10)}
    assert vue.lire_message_niveau(frais, now).niveau == 3
    assert vue.lire_message_niveau({**frais, "ts": iso(now - 300)}, now) is None   # juge mort
    assert vue.lire_message_niveau({"niveau": 7, "ts": iso(now)}, now) is None
    assert vue.lire_message_niveau(None, now) is None
    plusieurs = vue.lire_message_niveau({"niveau": 2, "sujet": None, "ts": iso(now)}, now)
    assert (plusieurs.niveau, plusieurs.sujet) == (1, None)


def test_plafonner():
    n = vue.Niveau(3, "alice", "argos")
    assert vue.plafonner(n, None).niveau == 1                       # registre absent
    assert vue.plafonner(vue.Niveau(3, "inconnu", "argos"), SUJETS).niveau == 1
    assert vue.plafonner(vue.Niveau(3, "guest", "argos"), SUJETS).niveau == 1
    assert vue.plafonner(n, SUJETS).niveau == 3


def presences(**zones):
    return {s: {"zone": z} for s, z in zones.items()}


def test_repli_coeos():
    seul = vue.niveau_coeos(presences(alice="home", bob="away", guest="away"), SUJETS)
    assert (seul.niveau, seul.sujet) == (2, "alice")
    piece = vue.niveau_coeos(presences(alice="bureau", bob="away", guest="away"), SUJETS)
    assert (piece.niveau, piece.sujet) == (2, "alice")            # une pièce = à la maison
    assert vue.niveau_coeos(presences(alice="home", bob="home", guest="away"), SUJETS).niveau == 1
    assert vue.niveau_coeos(presences(alice="home", bob="away", guest="home"), SUJETS).niveau == 1
    assert vue.niveau_coeos(presences(alice="home", bob="unknown", guest="away"), SUJETS).niveau == 1
    assert vue.niveau_coeos(presences(alice="away", bob="away", guest="away"), SUJETS).niveau == 0
    assert vue.niveau_coeos(presences(alice="away", bob="away", guest="home"), SUJETS).niveau == 1
    assert vue.niveau_coeos({"alice": {"zone": "home"}, "bob": None, "guest": {"zone": "away"}},
                            SUJETS).niveau == 1                      # Cœos illisible : prudence


def test_resoudre_repli_jamais_prive_ni_perso_en_fixe():
    surface = {"noeud_vision": "salon", "repli": "fixe", "niveau_repli": 3}
    n = vue.resoudre_niveau(surface, SUJETS, lire_mqtt=lambda _: None, lire_coeos=lambda _: {})
    assert (n.niveau, n.origine) == (1, "repli-fixe")
    surface = {"repli": "coeos"}
    n = vue.resoudre_niveau(surface, SUJETS, lire_mqtt=lambda _: None,
                            lire_coeos=lambda _: presences(alice="home", bob="away", guest="away"))
    assert (n.niveau, n.sujet, n.origine) == (2, "alice", "repli-coeos")


def test_resoudre_argos_prime_sur_le_repli():
    msg = {"niveau": 3, "sujet": "alice", "ts": iso(time.time())}
    n = vue.resoudre_niveau({"noeud_vision": "salon", "repli": "fixe"}, SUJETS, lire_mqtt=lambda _: msg)
    assert (n.niveau, n.sujet, n.origine) == (3, "alice", "argos")


def test_profil_voix_et_exceptions():
    cards = [{"id": "infra.llm.local", "source": "infra"}, {"id": "syncbox.tv", "source": "infra"},
             {"id": "external.weather", "source": "external"}]
    surface = {"voix": ["self", "ai", "external"], "exceptions": ["syncbox."]}
    assert ids(vue.profil(cards, surface)) == ["syncbox.tv", "external.weather"]
    assert vue.profil(cards, {}) == cards                      # sans profil : tout


def test_ipad_du_salon_sans_administration():
    conf = vue.charger_vue(RACINE / "vue" / "vue.yaml")
    ipad = conf["surfaces"]["salon-ipad"]
    assert "infra" not in ipad["voix"]
    assert vue.profil([{"id": "syncbox.tv", "source": "infra"}], ipad)   # la TV reste pilotable


# ── grammaire, patois, configuration versionnée ────────────────────────────────

def test_validate_portee():
    errs, warns = validate_stream([{"id": "a", "source": "self", "kind": "message", "title": "t",
                                    "portee": "secret"}], GRAMMAR)
    assert any("portee invalide" in e for e in errs)
    errs, warns = validate_stream([{"id": "a", "source": "self", "kind": "message", "title": "t",
                                    "portee": "perso"}], GRAMMAR)
    assert not errs and any("sans pour" in w for w in warns)
    errs, _ = validate_stream([{"id": "a", "source": "self", "kind": "message", "title": "t",
                                "portee": "perso", "pour": "Alice!"}], GRAMMAR)
    assert any("pour invalide" in e for e in errs)


def test_patois_propage_la_portee(monkeypatch):
    import patois
    monkeypatch.setattr(patois, "_get", lambda *a, **k: {"x": 1})
    p = {"source": "self", "portee": "perso", "pour": "alice", "fetch": {"d": "http://x"},
         "cards": [{"id": "self.a", "kind": "message", "title": "a"},
                   {"id": "self.b", "kind": "message", "title": "b", "portee": "prive"}]}
    out = {c["id"]: c for c in compile_patois(p)}
    assert out["self.a"]["portee"] == "perso" and out["self.a"]["pour"] == "alice"
    assert out["self.b"]["portee"] == "prive" and out["self.b"]["pour"] == "alice"


def test_tous_les_patois_versionnes_ont_une_portee():
    for p in load_patois():
        assert p.get("portee") in vue.PORTEES, p.get("object")
        if p["portee"] != "public":
            assert p.get("pour"), p.get("object")


def test_vue_yaml_versionne_classe_les_adaptateurs():
    conf = vue.charger_vue(RACINE / "vue" / "vue.yaml")
    regles = conf["adaptateurs"]
    for cid in ("external.weather", "external.bus", "external.parcels", "infra.services.ok"):
        assert vue.classer([{"id": cid}], regles)[0].get("portee"), cid
    assert vue.classer([{"id": "external.bus"}], regles)[0]["portee"] != "public"   # position GPS
    for nom, s in conf["surfaces"].items():
        assert s.get("jeton"), nom
        assert s.get("repli", "fixe") in ("fixe", "coeos"), nom


# ── route ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as hub
    (tmp_path / "vue.yaml").write_text(yaml.safe_dump({
        "adaptateurs": {"external.weather": {"portee": "public"}},
        "surfaces": {"salon": {"jeton": "JETON_SALON", "repli": "coeos"},
                     "vide": {"jeton": "JETON_ABSENT"}}}))
    (tmp_path / "sujets.json").write_text(json.dumps({"sujets": SUJETS}))
    monkeypatch.setattr(vue, "VUE_PATH", tmp_path / "vue.yaml")
    monkeypatch.setattr(vue, "SUJETS_PATH", str(tmp_path / "sujets.json"))
    monkeypatch.setattr(vue, "lire_niveau_mqtt", lambda _n: None)
    monkeypatch.setattr(vue, "lire_presences_coeos",
                        lambda _s, timeout=3: presences(alice="home", bob="away", guest="away"))
    monkeypatch.setattr(hub, "load_secret",
                        lambda n, **k: "s3cret" if n == "JETON_SALON" else k.get("default", ""))
    monkeypatch.setattr(hub, "collect", lambda sources=None: [
        {"id": "external.weather", "source": "external", "kind": "status", "title": "Météo", "ts": "2026-11-14T10:00:00"},
        {"id": "self.kb", "source": "self", "kind": "message", "title": "KB", "portee": "perso", "pour": "alice", "ts": "2026-11-14T10:00:00"},
        {"id": "ai.prive", "source": "ai", "kind": "message", "title": "Privé", "portee": "prive", "pour": "alice", "ts": "2026-11-14T10:00:00"},
        {"id": "self.bob", "source": "self", "kind": "message", "title": "M", "portee": "perso", "pour": "bob", "ts": "2026-11-14T10:00:00"},
    ])
    monkeypatch.setenv("FEED_STATE", str(tmp_path / "feed.json"))
    import feed
    monkeypatch.setattr(feed, "STATE_PATH", str(tmp_path / "feed.json"))
    return hub.app.test_client()


def test_route_surface_inconnue(client):
    r = client.get("/api/vue/nulle-part")
    assert r.status_code == 404 and r.mimetype == "application/problem+json"


def test_route_surface_non_provisionnee_ne_s_ouvre_pas(client):
    r = client.get("/api/vue/vide", headers={"Authorization": "Bearer "})
    assert r.status_code == 503 and r.get_json()["type"].endswith("surface-non-provisionnee")


def test_route_jeton_refuse(client):
    assert client.get("/api/vue/salon").status_code == 401
    assert client.get("/api/vue/salon", headers={"Authorization": "Bearer faux"}).status_code == 401


def test_route_filtre_cote_serveur(client):
    r = client.get("/api/vue/salon", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    v = r.get_json()
    assert (v["niveau"], v["sujet"], v["nom_sujet"], v["origine"]) == (2, "alice", "Alice", "repli-coeos")
    assert sorted(ids(v["feed"])) == ["external.weather", "self.kb"]         # ni privé, ni Bob
    assert "s3cret" not in r.get_data(as_text=True)
    assert all("pour" not in c and "portee" not in c for c in v["feed"])


def test_page_vue_ne_contient_aucune_donnee(client):
    r = client.get("/vue/salon")
    assert r.status_code == 200 and b"mln-cards.js" in r.data and b"KB" not in r.data
