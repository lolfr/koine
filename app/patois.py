#!/usr/bin/env python3
"""MLN — compilateur de patois.  patois + état live → Cards (grammaire).

Un « patois » = le dialecte déclaratif d'un type d'objet : OÙ lire son état
(`fetch`) et COMMENT cet état devient des cartes (`cards`), sans une ligne de
code par objet. Le hub charge tous les patois, fetch leur état, compile en Cards
valides (passées ensuite par validate.py). Ajouter un device = écrire un patois.

Format (cf. spec/mln-patois.md) — par carte :
  - value/detail/title : gabarits avec `{state.x}` / `{device.x}` (chemins pointés)
  - severity : liste de règles top-down `{when: {chemin: valeur}, level: ...}` ; 1er
    match gagne ; sinon `info`. Aucune couleur ici (invariant 1) — juste un niveau.
  - actions : `{label, intent, when?}` ; `when` = égalités (affiche le bouton si vrai)

Sûreté : pas d'`eval`. `when` = simples égalités ; `{interpolation}` = lecture de
chemin. Un fetch en échec → patois ignoré (pas de carte vide/mensongère).
"""
import json
import re
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import yaml

try:
    from secrets_helper import load_secret
except Exception:                       # hors conteneur (tests) : monkeypatché
    load_secret = None

PATOIS_DIR = Path(__file__).resolve().parent.parent / "patois"
TZ = ZoneInfo("Europe/Paris")   # affichage local, DST-correct (cf. grammaire)
_TOKEN = re.compile(r"\{([a-zA-Z0-9_.]+)\}")


def _get(url, timeout=5, token=None, auth_header="X-API-Token"):
    try:
        req = urllib.request.Request(url)
        if token:
            req.add_header(auth_header, token)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _resolve(path, ns):
    """Résout un chemin pointé ('state.wifi.ssid', 'data.entries.0.title') dans
    l'espace de noms. Indexe les dicts par clé et les listes par entier. None sinon."""
    cur = ns
    for k in str(path).split("."):
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        elif isinstance(cur, list) and k.lstrip("-").isdigit():
            i = int(k)
            if -len(cur) <= i < len(cur):
                cur = cur[i]
            else:
                return None
        else:
            return None
    return cur


def _interp(tmpl, ns):
    if not isinstance(tmpl, str):
        return tmpl
    def repl(m):
        v = _resolve(m.group(1), ns)
        return "" if v is None else str(v)
    return _TOKEN.sub(repl, tmpl).strip()


def _match(when, ns):
    """True si toutes les égalités {chemin: valeur} de `when` sont vérifiées."""
    if not when:
        return True
    return all(_resolve(path, ns) == expected for path, expected in when.items())


def load_patois():
    out = []
    if PATOIS_DIR.is_dir():
        for f in sorted(PATOIS_DIR.glob("*.patois.yaml")):
            try:
                p = yaml.safe_load(f.read_text(encoding="utf-8"))
                if isinstance(p, dict):
                    out.append(p)
            except Exception:
                pass
    return out


def compile_patois(p):
    """patois → [Card]. Fetch l'état, interpole, dérive severity + actions."""
    fetch = p.get("fetch") or {}
    tok_name = fetch.get("auth_token")
    auth_header = fetch.get("auth_header", "X-API-Token")
    token = None
    if tok_name and load_secret:
        try:
            token = load_secret(tok_name)
        except Exception:
            token = None
    ns, any_data = {}, False
    for name, url in fetch.items():
        if name in ("ttl", "auth_token", "auth_header"):
            continue
        data = _get(url, token=token, auth_header=auth_header)
        ns[name] = data or {}
        any_data = any_data or bool(data)
    if not any_data:                      # objet injoignable → on ne montre rien
        return []
    ttl = fetch.get("ttl")
    src = p.get("source")
    now = datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S")
    cards = []
    for c in p.get("cards", []):
        if "when" in c and not _match(c.get("when"), ns):
            continue                      # carte conditionnelle : silence si `when` non vérifié (invariant 6)
        sev = "info"
        for rule in (c.get("severity") or []):
            if _match(rule.get("when"), ns):
                sev = rule.get("level", "info")
                break
        card = {"id": c["id"], "source": src, "kind": c["kind"],
                "severity": sev, "title": _interp(c.get("title", ""), ns), "ts": now}
        # portée (vue par surface, 14/11) : la carte peut surcharger celle du patois
        for k in ("portee", "pour"):
            if c.get(k, p.get(k)):
                card[k] = c.get(k, p.get(k))
        if ttl:
            card["ttl"] = ttl
        items_from = c.get("items_from")
        if items_from:
            arr = _resolve(items_from, ns)
            if not isinstance(arr, list) or not arr:
                continue                       # tableau vide/absent → pas de carte (fraîcheur = silence)
            it = c.get("item") or {}
            items = []
            for elem in arr:
                ins = dict(ns)
                ins["item"] = elem
                item_card = {
                    "id": _interp(it.get("id", ""), ins),
                    "source": src,
                    "kind": it.get("kind", "message"),
                    "severity": "info",
                    "title": _interp(it.get("title", ""), ins),
                }
                iv = _interp(it.get("value"), ins)
                if iv not in (None, ""):
                    item_card["value"] = iv
                idet = _interp(it.get("detail"), ins)
                if idet:
                    item_card["detail"] = idet
                iacts = [{"label": _interp(a["label"], ins), "intent": _interp(a["intent"], ins)}
                         for a in (it.get("actions") or []) if _match(a.get("when"), ins)]
                if iacts:
                    item_card["actions"] = iacts
                items.append(item_card)
            det = _interp(c.get("detail"), ns)   # une carte `list` peut porter un sous-titre
            if det:
                card["detail"] = det
            card["items"] = items
            cards.append(card)
            continue
        val = _interp(c.get("value"), ns)
        if val not in (None, ""):
            card["value"] = val
        det = _interp(c.get("detail"), ns)
        if det:
            card["detail"] = det
        acts = [{"label": _interp(a["label"], ns), "intent": a["intent"]}
                for a in (c.get("actions") or []) if _match(a.get("when"), ns)]
        if acts:
            card["actions"] = acts
        cards.append(card)
    return cards


def patois_cards(source=None):
    """Toutes les cartes issues des patois (filtrées par voix si fournie)."""
    out = []
    for p in load_patois():
        if source and p.get("source") != source:
            continue
        out += compile_patois(p)
    return out

