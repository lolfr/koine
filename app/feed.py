#!/usr/bin/env python3
"""feed.py — l'ÉDITEUR du flux (grammaire v0.5, section `feed:`).

/api/cards reste le flux BRUT (inspection). /api/feed est le flux ÉDITÉ que
rendent les surfaces (board terminal, verre, watch, pet). L'éditeur, c'est le
hub : un renderer ne trie ni ne coupe.

Les invariants 7 (INSTANT) et 8 (NOUVEAUTÉ) deviennent exécutables ici :
  1. mortalité  — now > ts+ttl -> la carte n'entre pas (sauf résidente).
  2. nouveauté  — contenu inchangé -> ts clampé au premier-vu (info/ok
                  seulement ; warn/crit vivent tant que la condition tient).
  3. tri        — severity desc, puis ts desc.
  4. cap        — résidentes d'abord, puis les mieux classées, avec un QUOTA
                  PAR SOURCE (décret Laurent 2026-09-14 : « chaque section a
                  son propre quota de 3 cartes affichables »). Le tri était
                  plat : une source pouvait rafler toutes les places et vider
                  une colonne entière — au 14/09 la colonne « Moi » du board
                  était vide alors que deux cartes `self` étaient produites.
  5. concision  — une list entre avec 3 items max (les plus graves d'abord).

État de nouveauté : petit JSON sous /tmp (verrou fcntl — gunicorn a 2 workers,
dernier écrit gagne, une course ne coûte qu'un clamp raté). Perte au restart =
acceptable : au pire une carte inchangée revit une fenêtre.
"""
import fcntl
import hashlib
import json
import os
from datetime import datetime, timedelta

STATE_PATH = os.getenv("FEED_STATE", "/tmp/koine-feed-state.json")
STATE_RETENTION_DAYS = 7          # une entrée plus vue depuis 7 j est oubliée
LIST_ITEMS_MAX = 3                # concision : items visibles d'une list au flux
PER_SOURCE_MAX = 3                # quota par voix (infra/self/ai/external)
SEV_RANK = {"info": 0, "ok": 1, "warn": 2, "crit": 3}
CLAMPABLE = {"info", "ok"}        # invariant 8 : warn/crit échappent au clamp


def _load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            return json.load(f)
    except Exception:
        return {}


def _save_state(state):
    try:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            json.dump(state, f)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass                       # l'état de nouveauté est un confort, pas une vérité


def _content_hash(card):
    """Empreinte du CONTENU dit (pas des horloges) : même contenu = même carte."""
    items = [(i.get("title"), i.get("value"), i.get("detail"), i.get("severity"))
             for i in card.get("items", [])]
    basis = [card.get("title"), card.get("value"), card.get("unit"),
             card.get("detail"), card.get("severity", "info"), items]
    return hashlib.sha1(json.dumps(basis, ensure_ascii=False,
                                   default=str).encode("utf-8")).hexdigest()[:16]


def _parse_ts(card):
    try:
        return datetime.fromisoformat(str(card["ts"]))
    except Exception:
        return None


def _clip_list(card):
    """Concision : une list entre au flux avec ses 3 items les plus parlants."""
    items = card.get("items") or []
    if len(items) <= LIST_ITEMS_MAX:
        return card
    ranked = sorted(items, key=lambda i: SEV_RANK.get(i.get("severity", "info"), 0),
                    reverse=True)                      # tri stable : l'ordre du producteur survit
    clipped = dict(card)
    clipped["items"] = ranked[:LIST_ITEMS_MAX]
    clipped["more"] = len(items) - LIST_ITEMS_MAX      # le renderer dit « +N »
    return clipped


def edit_feed(cards, now, max_cards=12, per_source=PER_SOURCE_MAX):
    """[Card] bruts -> (feed, editorial). Applique la section `feed:` de la grammaire."""
    state = _load_state()
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%S")
    kept_residents, candidates = [], []
    dropped = {"dead": 0, "cap": 0, "quota": 0}

    for card in cards:
        card = dict(card)
        sev = card.get("severity", "info")
        entry = state.get(card["id"])

        # invariant 8 — nouveauté : contenu inchangé -> ts clampé au premier-vu
        h = _content_hash(card)
        if entry and entry.get("h") == h:
            if sev in CLAMPABLE and entry.get("ts"):
                card["ts"] = entry["ts"]
            entry["seen"] = now_iso
        else:
            entry = {"h": h, "ts": card.get("ts") or now_iso, "seen": now_iso}
        state[card["id"]] = entry

        if card.get("resident"):
            kept_residents.append(card)               # une résidente ne meurt pas
            continue

        # invariant 7 — mortalité : passé ts+ttl, la carte est morte
        ts, ttl = _parse_ts(card), card.get("ttl")
        if ts is not None and isinstance(ttl, int) and ttl > 0:
            if now.replace(tzinfo=None) > ts.replace(tzinfo=None) + timedelta(seconds=ttl):
                dropped["dead"] += 1
                continue
        candidates.append(card)

    # oubli : une entrée d'état plus revue depuis STATE_RETENTION_DAYS disparaît
    horizon = (now - timedelta(days=STATE_RETENTION_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    state = {k: v for k, v in state.items() if v.get("seen", now_iso) >= horizon}
    _save_state(state)

    # tri : la hiérarchie à plat (crit d'abord, puis le plus récent)
    candidates.sort(key=lambda c: (SEV_RANK.get(c.get("severity", "info"), 0),
                                   c.get("ts") or ""), reverse=True)

    # Quota par source, PUIS plafond global. Les résidentes comptent dans le
    # quota de leur voix : « 3 par section » se compte en cartes affichées, pas
    # en cartes candidates, sinon une voix à résidente en obtiendrait 4.
    used = {}
    for c in kept_residents:
        used[c.get("source")] = used.get(c.get("source"), 0) + 1
    picked = []
    for c in candidates:                              # déjà triées : les meilleures d'abord
        src = c.get("source")
        if used.get(src, 0) >= per_source:
            dropped["quota"] += 1
            continue
        if len(kept_residents) + len(picked) >= max_cards:
            dropped["cap"] += 1
            continue
        used[src] = used.get(src, 0) + 1
        picked.append(c)
    feed = [_clip_list(c) for c in kept_residents + picked]
    return feed, {"in": len(cards), "kept": len(feed), "by_source": used, **dropped}
