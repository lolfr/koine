"""Tests de l'éditeur de flux — quota par voix (décret Laurent 2026-09-14).

Le tri était plat : une voix pouvait rafler toutes les places et vider une
colonne entière. Constaté le 14/09 sur le board (qui demandait max=5) : la
colonne « Moi » était VIDE alors que deux cartes `self` étaient produites.
"""
import os
import tempfile
from datetime import datetime

import feed


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _card(cid, source, sev="info", ts=None, **kw):
    c = {"id": cid, "source": source, "kind": "status", "severity": sev,
         "title": cid, "ts": ts or _iso(NOW)}
    c.update(kw)
    return c


NOW = datetime(2026, 9, 14, 10, 0, 0)


def _isolate(monkeypatch):
    """L'état de nouveauté vit dans un fichier : un test ne doit pas hériter
    du clamp d'un autre (ni du /tmp de la machine)."""
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    monkeypatch.setattr(feed, "STATE_PATH", path)


def test_chaque_voix_garde_son_quota(monkeypatch):
    _isolate(monkeypatch)
    cards = ([_card(f"external.{i}", "external") for i in range(5)] +
             [_card("self.a", "self"), _card("self.b", "self")])
    out, ed = feed.edit_feed(cards, NOW)
    srcs = [c["source"] for c in out]
    assert srcs.count("external") == 3, "une voix ne prend pas plus que son quota"
    assert srcs.count("self") == 2, "les cartes `self` ne doivent plus être évincées"
    assert ed["quota"] == 2


def test_une_voix_seule_ne_depasse_pas_son_quota(monkeypatch):
    _isolate(monkeypatch)
    out, ed = feed.edit_feed([_card(f"infra.{i}", "infra") for i in range(9)], NOW)
    assert len(out) == 3
    assert ed["quota"] == 6 and ed["cap"] == 0


def test_le_plafond_global_tient_4_voix_x_3(monkeypatch):
    _isolate(monkeypatch)
    cards = [_card(f"{s}.{i}", s)
             for s in ("infra", "self", "ai", "external") for i in range(3)]
    out, ed = feed.edit_feed(cards, NOW)
    assert len(out) == 12, "12 = 4 voix x 3 ; le plafond ne doit pas recouper"
    assert ed["cap"] == 0 and ed["quota"] == 0
    assert ed["by_source"] == {"infra": 3, "self": 3, "ai": 3, "external": 3}


def test_dans_une_voix_le_plus_grave_passe_dabord(monkeypatch):
    _isolate(monkeypatch)
    cards = [_card("infra.info1", "infra"), _card("infra.info2", "infra"),
             _card("infra.info3", "infra"), _card("infra.crit", "infra", sev="crit")]
    out, _ = feed.edit_feed(cards, NOW)
    assert "infra.crit" in [c["id"] for c in out], \
        "le quota ne doit pas écarter une carte critique au profit d'infos"


def test_une_residente_compte_dans_le_quota_de_sa_voix(monkeypatch):
    _isolate(monkeypatch)
    cards = ([_card("external.weather", "external", resident=True)] +
             [_card(f"external.{i}", "external") for i in range(4)])
    out, ed = feed.edit_feed(cards, NOW)
    assert len(out) == 3, "sinon une voix à résidente obtiendrait 4 places"
    assert ed["by_source"]["external"] == 3
    assert "external.weather" in [c["id"] for c in out]


def test_le_plafond_global_reste_applicable(monkeypatch):
    _isolate(monkeypatch)
    cards = [_card(f"{s}.{i}", s)
             for s in ("infra", "self", "ai", "external") for i in range(3)]
    out, ed = feed.edit_feed(cards, NOW, max_cards=5)
    assert len(out) == 5 and ed["cap"] == 7


def test_une_carte_morte_nentre_pas(monkeypatch):
    _isolate(monkeypatch)
    vieux = _iso(datetime(2026, 9, 14, 8, 0, 0))
    out, ed = feed.edit_feed([_card("self.vieille", "self", ts=vieux, ttl=60)], NOW)
    assert out == [] and ed["dead"] == 1
