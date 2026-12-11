#!/usr/bin/env python3
"""mln-hub — le hub unifié (strangler-fig par-dessus l'ancien site).

Articule les données éparses en un flux de `Card` (grammaire MLN v0.3.0), validé
contre la grammaire avant d'être servi, puis rendu en verre (tokens compilés).
Le renderer ne connaît aucune couleur ; il pose data-source/data-sev, le CSS traduit.

Couches :
  - adapters : 1 fonction par voix (infra/self/ai/external) -> [Card]. (M0 = seed)
  - /api/cards : agrège + VALIDE (garde grammaticale) + sert.
  - /api/nav   : dérive les sections (count + alert) des cartes. Jamais saisi à la main.
  - /api/intent: exécute une intention. mqtt: = fire-and-forget (Mosquitto mln-network).
                 cap: = REST via Jarvis (501 tant que Jarvis n'est pas Phase 1 -> grisé).

Auth : le middleware `sso` du reverse proxy (passkey) protège hub.example.com, MAIS le port publié
du conteneur le contourne (LAN, VPN, conteneurs voisins). Depuis le 14/11
les routes qui AGISSENT (/api/intent, /api/jarvis/*) vérifient elles-mêmes la session (garde.py) ;
/api/vue/<surface> exige le jeton de la surface. La LECTURE (/api/feed…) reste ouverte : piste 2.
"""
import os
import re
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from zoneinfo import ZoneInfo
from pathlib import Path

import yaml
from flask import Flask, Response, jsonify, request, render_template_string

from validate import validate_stream
from patois import compile_patois, load_patois
from secrets_helper import load_secret

ROOT = Path(__file__).resolve().parent
GRAMMAR = yaml.safe_load((ROOT.parent / "spec" / "mln-card.grammar.yaml").read_text(encoding="utf-8"))
TZ = ZoneInfo("Europe/Paris")                # affichage local, DST-correct (cf. grammaire)
MQTT_HOST = os.getenv("MQTT_HOST", "mqtt")   # Mosquitto de mln-network
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER = os.getenv("MQTT_USER", "")            # user broker scopé (write syncbox/#) — pas un secret
MQTT_PASS = load_secret("MQTT_PASS", default="")  # via courtier (/run/secrets) ; vide -> publie en anonyme
DOCKER_PROXY = os.getenv("DOCKER_PROXY", "")      # socket-proxy read-only (CONTAINERS=1) ; vide -> voix infra muette
MLN_API = os.getenv("MLN_API", "http://mln-api:5000")  # bus + météo (même réseau mln-network)
LIFEOS_INGEST = os.getenv("LIFEOS_INGEST_URL", "http://localhost:5063")  # rail Q/R (qr: -> /api/ack)
# Service de suivi de colis (/api/parcels). Absent ou injoignable -> pas de carte Colis.
PARCELS_API = os.getenv("PARCELS_API", "http://localhost:5103")
PARCELS_KEY = load_secret("PARCELS_BRIDGE_API_KEY", default="")       # via courtier ; vide -> pas de carte colis


def _mqtt_auth():
    return {"username": MQTT_USER, "password": MQTT_PASS} if (MQTT_USER and MQTT_PASS) else None

app = Flask(__name__)


def _now():
    return datetime.now(TZ)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


# ── ADAPTERS — une voix = une fonction -> [Card]. M1 : infra = lecteur réel.
# (self/ai/external restent graine en attendant leur tour : external -> self -> ai.)

_EXIT_CODE = re.compile(r"Exited \((\d+)\)")          # "Exited (0) 2 days ago" -> code de sortie


def _docker_containers():
    """Liste des conteneurs via le socket-proxy read-only. None si injoignable."""
    if not DOCKER_PROXY:
        return None
    try:
        # 6 s : dockerd met 1,3-4,9 s à lister ~190 conteneurs sous charge (mesuré le 01/10,
        # 4 s faisait taire la voix infra). Collecte parallèle → reste sous les 8 s du board.
        with urllib.request.urlopen(f"{DOCKER_PROXY}/containers/json?all=1", timeout=6) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        app.logger.warning("docker-proxy injoignable: %s", e)
        return None


def infra_cards():
    """Santé des conteneurs, lue en direct (socket-proxy read-only).

    Invariant 6 (PERTINENCE) : on ne montre une carte que si elle a une prise.
      - un conteneur planté (exit ≠ 0, dead) -> crit ; flapping/unhealthy -> warn ;
      - un `Exited (0)` = arrêt propre / sidecar one-shot fini -> SILENCE (pas une panne) ;
      - tout sain -> un seul statut calme (prise quotidienne : on jette un œil, rassuré).
    Proxy injoignable -> la voix infra se tait plutôt que de mentir.
    """
    n = _now()
    conts = _docker_containers()
    if conts is None:
        return []
    failed, healthy = [], 0
    for c in conts:
        name = (c.get("Names") or ["/?"])[0].lstrip("/")
        state = c.get("State", "")           # running|exited|restarting|paused|created|dead
        status = c.get("Status", "")         # "Up 3 days (healthy)" / "Exited (0) ..." / ...
        sev = None
        if state == "running":
            if "(unhealthy)" in status:
                sev = "warn"
            else:
                healthy += 1
                continue
        elif state in ("exited", "dead"):
            m = _EXIT_CODE.search(status)
            code = int(m.group(1)) if m else (1 if state == "dead" else 0)
            if code != 0 or state == "dead":
                sev = "crit"                 # vrai crash
            else:
                continue                     # Exited (0) -> arrêt propre, on se tait
        elif state == "restarting":
            sev = "warn"                     # flapping
        else:
            continue                         # paused/created/… : ni sain ni en panne
        failed.append({"id": f"infra.svc.{name}", "source": "infra", "kind": "status",
                       "severity": sev, "title": name, "value": status or state})
    total = len(conts)
    if failed:
        worst = "crit" if any(f["severity"] == "crit" for f in failed) else "warn"
        return [{"id": "infra.services.down", "source": "infra", "kind": "list", "severity": worst,
                 "title": "Services en échec", "detail": f"{len(failed)} en échec · {healthy} actifs",
                 "ts": _iso(n), "ttl": 30, "items": failed}]
    return [{"id": "infra.services.ok", "source": "infra", "kind": "status", "severity": "ok",
             "title": "Services", "value": f"{healthy} actifs",
             "detail": f"{total} conteneurs · aucun en échec", "ts": _iso(n), "ttl": 30}]


def self_cards():
    # Voix `self` : le contenu réel vient des patois (knowledge, projets). Le mandala santé est
    # retiré depuis le 14/11 (décision Laurent).
    # Graine de démo M0 retirée (2026-06-29).
    return []


def ai_cards():
    # Voix `ai` : pas encore de source réelle (cap: non câblé) -> silence.
    # Graine de démo M0 retirée (2026-06-29).
    return []


# ── external : voix RÉELLE (mln-api). Banc d'essai ttl/stale : données non-perso,
#    qui périment vite (bus) ou lentement (météo). Colis = à venir (service séparé).

_WX_FR = {  # OpenWeather -> FR (les libellés courants ; inconnu -> tel quel)
    "clear sky": "ciel dégagé", "few clouds": "quelques nuages",
    "scattered clouds": "nuages épars", "broken clouds": "nuageux",
    "overcast clouds": "couvert", "light rain": "pluie faible",
    "moderate rain": "pluie", "heavy intensity rain": "forte pluie",
    "shower rain": "averses", "rain": "pluie", "thunderstorm": "orage",
    "snow": "neige", "mist": "brume", "fog": "brouillard", "haze": "brume",
}

# Colis (codes du bridge) → libellé FR + sévérité. Actifs = {2,3,4,6,7,8}.
# (19/10) Les codes numériques ParcelApp vivaient ici ; mln-parcels sert des statuts nommés →
# le vocabulaire est dans parcels_fmt.STATUS_FR / WARN_STATUSES, testable sans flask.


def _api_get(path, timeout=5):
    try:
        with urllib.request.urlopen(f"{MLN_API}{path}", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        app.logger.warning("mln-api %s KO: %s", path, e)
        return None


def _bus_card(n):
    """UN SEUL arrêt — le plus proche de moi — et ses prochains départs.

    Le hub n'est pas l'app : il dit le nécessaire, pas la couverture. On lit la
    position (OwnTracks, exposée dans le payload sans-param), on rappelle en mode
    position-aware (`?lat=&lng=` → arrêts proches + `dist_m`), on retient l'arrêt
    le plus proche ayant un départ, et on n'affiche QUE lui (un départ par ligne,
    le plus tôt). Sans position → l'arrêt du prochain bus.
    """
    base = _api_get("/api/bus/next")
    if not isinstance(base, dict):
        return None
    pos = base.get("position") or {}
    lat, lng = pos.get("lat"), pos.get("lng")
    data, located = base, False
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        near = _api_get(f"/api/bus/next?lat={lat}&lng={lng}")
        if isinstance(near, dict) and near.get("tiles"):
            data, located = near, True
    deps = []                                 # (dist_m, minutes, line, direction, stop)
    for t in data.get("tiles", []):
        line = t.get("line_ref", "?")
        for s in t.get("stops", []):
            mins = (s.get("next") or {}).get("minutes")
            if not isinstance(mins, (int, float)):
                continue
            d = s.get("dist_m")
            d = d if isinstance(d, (int, float)) else 10 ** 9
            deps.append((d, mins, line, s.get("direction", ""), s.get("stop_name", "")))
    if not deps:
        return None
    nearest_stop = min(deps, key=lambda e: (e[0], e[1]))[4]    # l'arrêt le + proche (puis le + tôt)
    nearest_dist = min(e[0] for e in deps if e[4] == nearest_stop)
    soonest_by_line = {}                      # un départ par ligne à cet arrêt : le plus tôt
    for d, mins, line, direction, stop in deps:
        if stop != nearest_stop:
            continue
        if line not in soonest_by_line or mins < soonest_by_line[line][0]:
            soonest_by_line[line] = (mins, direction)
    lines = sorted(((m, l, ddirection) for l, (m, ddirection) in soonest_by_line.items()))
    items = []
    for i, (mins, line, direction) in enumerate(lines[:3]):
        items.append({"id": f"external.bus.{i}", "source": "external", "kind": "status",
                      "severity": "warn" if mins <= 3 else "info",          # <=3 min -> il faut y aller
                      "title": f"{line} → {direction}", "value": f"{int(mins)} min"})
    worst = "warn" if any(it["severity"] == "warn" for it in items) else "info"
    detail = f"{nearest_stop} · {int(nearest_dist)} m" if (located and nearest_dist < 10 ** 9) else nearest_stop
    return {"id": "external.bus", "source": "external", "kind": "list", "severity": worst,
            "title": "Prochains bus", "detail": detail, "ts": _iso(n), "ttl": 60, "items": items}


def _weather_card(n):
    """Heure courante (1ʳᵉ tranche de la prévision). Prise = sortir couvert / parapluie."""
    hourly = _api_get("/api/weather/hourly")
    if not isinstance(hourly, list) or not hourly:
        return None
    h = hourly[0]
    temp, feels = h.get("temp"), h.get("feels_like")
    pop, precip, wind = h.get("pop") or 0, h.get("precipAmount") or 0, h.get("windKmh")
    desc = _WX_FR.get(str(h.get("desc", "")).lower(), h.get("desc", ""))
    sev = "warn" if (pop >= 0.6 or precip >= 1) else "info"     # pluie qui arrive
    bits = []
    if feels is not None:
        bits.append(f"ressenti {round(feels)}°")
    if pop:
        bits.append(f"pluie {round(pop * 100)} %")
    if wind:
        bits.append(f"vent {round(wind)} km/h")
    card = {"id": "external.weather", "source": "external", "kind": "status", "severity": sev,
            "title": "Météo", "detail": " · ".join(bits), "ts": _iso(n), "ttl": 1800,
            "resident": True}   # pilier du flux (grammaire v0.5, feed.residents)
    if temp is not None:
        card["value"] = f"{round(temp)}° · {desc}".strip(" ·")
    return card


def _parcels_card(n):
    """Colis actifs, lus sur mln-parcels (`/api/parcels` : expéditions actives + statut).
    Prise = quoi arrive / quoi retirer. Par colis : transporteur (gras) + produit/vendeur + état.
    mln-parcels ne demande pas de clé ; on envoie l'ancienne si elle est provisionnée, sans en
    dépendre (avant, clé absente = carte muette, une panne de plus invisible)."""
    from parcels_fmt import item_from_shipment
    headers = {"X-Api-Key": PARCELS_KEY} if PARCELS_KEY else {}
    try:
        req = urllib.request.Request(f"{PARCELS_API}/api/parcels", headers=headers)
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        app.logger.warning("mln-parcels KO: %s", e)
        return None

    items = []
    for i, p in enumerate(data.get("parcels") or []):
        it = item_from_shipment(p, i)
        if it:
            items.append(it)
    if not items:                                    # rien en route -> pas de carte
        return None
    worst = "warn" if any(i["severity"] == "warn" for i in items) else "info"
    return {"id": "external.parcels", "source": "external", "kind": "list", "severity": worst,
            "title": "Colis", "detail": f"{len(items)} en cours", "ts": _iso(n), "ttl": 600,
            "items": items}
def external_cards():
    n = _now()
    return [c for c in (_bus_card(n), _weather_card(n), _parcels_card(n)) if c]


ADAPTERS = {"infra": infra_cards, "self": self_cards, "ai": ai_cards, "external": external_cards}
SOURCE_ORDER = GRAMMAR["hierarchy"]["source_order"]
SEV_RANK = {"info": 0, "ok": 1, "warn": 2, "crit": 3}


def collect(sources=None):
    """Adapters + patois, fetchés EN PARALLÈLE, cartes rendues dans l'ordre des voix.

    En série, la latence était la SOMME des sources (docker-proxy ≤ 4 s, rnr ~2-3 s,
    syncbox 2 × ~1,5 s…) : 8-16 s sous charge le 01/10, au-delà du timeout de 8 s
    du board → « hub injoignable: ReadTimeout ». En parallèle, elle vaut la plus lente.
    """
    jobs = []
    patois = load_patois()
    for src in (sources or SOURCE_ORDER):
        fn = ADAPTERS.get(src)
        if fn:
            jobs.append(fn)                                              # M0 : adapter de la voix
        jobs += [partial(compile_patois, p) for p in patois if p.get("source") == src]  # M1 : patois
    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        results = list(ex.map(lambda job: job(), jobs))                  # map garde l'ordre
    return [c for r in results for c in r]


# ── ROUTES ───────────────────────────────────────────────────────────────────

@app.get("/api/cards")
def api_cards():
    src = request.args.get("source")
    cards = collect([src] if src in ADAPTERS else None)
    errs, warns = validate_stream(cards, GRAMMAR)     # GARDE grammaticale
    if errs:                                          # un nœud non conforme ne sort jamais
        return jsonify({"error": "grammar", "details": errs[:10]}), 500
    return jsonify({"cards": cards, "grammar_version": GRAMMAR["meta"]["grammar_version"],
                    "warnings": warns})


@app.get("/api/feed")
def api_feed():
    """Le flux ÉDITÉ (grammaire v0.5, section feed:) : mortalité, nouveauté,
    tri, quota de 3 par voix puis cap 12 résidentes comprises, concision.
    Les surfaces rendent CE flux."""
    from feed import edit_feed
    cards = collect()
    errs, warns = validate_stream(cards, GRAMMAR)     # même garde que /api/cards
    if errs:
        return jsonify({"error": "grammar", "details": errs[:10]}), 500
    # ?max= : plafond GLOBAL, résidentes comprises. Depuis le 14/09 le vrai
    # limiteur est le quota par voix (feed.PER_SOURCE_MAX = 3) ; ce plafond
    # n'est plus qu'un filet. Il ne doit donc PAS descendre sous
    # 4 voix x 3 = 12, sinon il recoupe arbitrairement ce que le quota vient
    # d'équilibrer — c'était le cas avec l'ancien défaut de 6 et son plafond
    # dur de 8 : le board demandait 5 et la colonne « Moi » finissait vide.
    mx = min(16, max(1, request.args.get("max", 12, type=int) or 12))
    feed, editorial = edit_feed(cards, _now(), max_cards=mx)
    return jsonify({"feed": feed, "editorial": editorial,
                    "grammar_version": GRAMMAR["meta"]["grammar_version"],
                    "warnings": warns})


# ── VUE PAR SURFACE (14/11/2026, grammaire 0.6) ──
# Une surface partagée (iPad du salon) reçoit le flux ÉDITÉ, restreint à ce que le niveau de qui la
# regarde autorise. Le filtre est ICI, jamais dans la page. Le port publié du hub n'est pas derrière
# le SSO : la route exige donc le jeton de la surface (Authorization: Bearer), sans repli ouvert.

def _probleme(status, type_, title, detail, retry_after=None):
    from vue import probleme
    corps, code = probleme(status, type_, title, detail, request.path)
    rep = Response(json.dumps(corps, ensure_ascii=False), status=code, mimetype="application/problem+json")
    if retry_after:
        rep.headers["Retry-After"] = str(retry_after)
    return rep


@app.get("/api/vue/<surface>")
def api_vue(surface):
    from feed import edit_feed
    from vue import charger_sujets, charger_vue, classer, filtrer, jeton_valide, profil, resoudre_niveau
    conf = charger_vue()
    s = (conf.get("surfaces") or {}).get(surface)
    if not s:
        return _probleme(404, "surface-inconnue", "Surface inconnue", "aucune surface de ce nom dans vue.yaml")
    attendu = load_secret(s["jeton"], fallback_env=False, default="") if s.get("jeton") else ""
    if not attendu:                                  # jamais ouverte par défaut
        return _probleme(503, "surface-non-provisionnee", "Surface non provisionnée",
                         "le jeton de la surface est absent du coffre (courtier)")
    auth = request.headers.get("Authorization", "")
    fourni = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not jeton_valide(fourni, attendu):
        return _probleme(401, "jeton-surface", "Jeton de surface refusé", "jeton absent ou invalide")

    sujets = charger_sujets()
    n = resoudre_niveau(s, sujets)
    cards = classer(collect(), conf.get("adaptateurs"))
    errs, _warns = validate_stream(cards, GRAMMAR)
    if errs:
        return _probleme(500, "grammaire", "Carte non conforme", f"{len(errs)} erreur(s) de grammaire")
    feed, editorial = edit_feed(profil(filtrer(cards, n.niveau, n.sujet), s), _now(), max_cards=6)
    nom_sujet = ((sujets or {}).get(n.sujet) or {}).get("nom") if n.sujet else None
    return jsonify({"surface": surface, "nom": s.get("nom", surface),
                    "niveau": n.niveau, "sujet": n.sujet, "nom_sujet": nom_sujet,
                    "origine": n.origine, "notes": n.notes,
                    "feed": feed, "editorial": editorial,
                    "grammar_version": GRAMMAR["meta"]["grammar_version"]})


@app.get("/vue/<surface>")
def page_vue(surface):
    """Coquille SANS donnée : le jeton arrive dans le fragment (#t=…, jamais envoyé au serveur ni
    journalisé), la page le garde en localStorage et appelle /api/vue/<surface> avec."""
    return render_template_string(VUE, surface=surface)


@app.get("/api/nav")
def api_nav():
    """Sections DÉRIVÉES des cartes : count = nb de cartes, alert = severity max."""
    by_src = {}
    for c in collect():
        by_src.setdefault(c["source"], []).append(c)
    navs = [{"id": "nav.home", "label": "Accueil", "source": None, "link": "app:home"}]
    labels = {"infra": "Infra", "self": "Moi", "ai": "Chi'tta", "external": "Monde"}
    for src in SOURCE_ORDER:
        cs = by_src.get(src, [])
        sev = max((SEV_RANK[c.get("severity", "info")] for c in cs), default=0)
        sec = {"id": f"nav.{src}", "label": labels[src], "source": src, "link": f"app:{src}",
               "count": len(cs)}
        if sev >= 1:
            sec["alert"] = {1: "ok", 2: "warn", 3: "crit"}[sev]
        navs.append(sec)
    return jsonify({"nav_sections": navs})


def _jeton_parmi(section):
    """Bearer → (nom, déclaration) de l'entrée de vue.yaml `section` (surfaces | services) dont
    c'est le jeton (valeur dans le coffre), sinon (None, None)."""
    from vue import charger_vue, jeton_valide
    auth = request.headers.get("Authorization", "")
    fourni = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not fourni:
        return None, None
    for nom, d in (charger_vue().get(section) or {}).items():
        attendu = load_secret(d["jeton"], fallback_env=False, default="") if d.get("jeton") else ""
        if jeton_valide(fourni, attendu):
            return nom, d
    return None, None


def _surface_du_jeton():
    return _jeton_parmi("surfaces")[0]


def _acteur(capacite):
    """Personne au nom de qui l'appel agit, ou None :
    1. session SSO vérifiée par le hub (cookie mln_sso → webauthn), dans KOINE_ACTEURS ;
    2. jeton de SERVICE déclaré dans vue.yaml (« un jeton par service », 14/11) autorisé pour
       `capacite` (intent | jarvis) et agissant pour une personne de KOINE_ACTEURS."""
    from garde import COOKIE, acteur_verifie, acteurs
    uid = acteur_verifie(request.cookies.get(COOKIE))
    if uid:
        return uid
    _nom, svc = _jeton_parmi("services")
    if svc and capacite in (svc.get("peut") or []) and svc.get("agit_pour") in acteurs():
        return svc["agit_pour"]
    return None


_REFUS_ACTEUR = (401, "session-requise", "Session requise",
                 "agir par le hub demande une session SSO vérifiée ou un jeton de service déclaré")


@app.post("/api/intent")
def api_intent():
    """Résout une intention. mqtt: publie (fire-and-forget) ; cap: -> Jarvis (501 pré-Phase-1).
    Garde (14/11) : session SSO vérifiée d'un acteur, OU jeton de surface pour `mqtt:` seul."""
    intent = (request.get_json(force=True, silent=True) or {}).get("intent", "")
    if intent == "dismiss" or not intent:
        return jsonify({"ok": True, "note": "local"})
    scheme, _, target = intent.partition(":")
    if not _acteur("intent"):
        from garde import SCHEMES_SURFACE
        surface = _surface_du_jeton()
        if not surface:
            return _probleme(*_REFUS_ACTEUR)
        if scheme not in SCHEMES_SURFACE:
            return _probleme(403, "intent-surface", "Intention interdite à une surface",
                             f"une surface ne peut publier que {sorted(SCHEMES_SURFACE)}")
    if scheme == "mqtt":
        try:
            import paho.mqtt.publish as publish
            publish.single(target, payload="1", hostname=MQTT_HOST, port=MQTT_PORT,
                           auth=_mqtt_auth(), client_id=f"mln-hub-{os.getpid()}", keepalive=5)
            return jsonify({"ok": True, "transport": "mqtt", "topic": target})
        except Exception as e:                        # fire-and-forget : on n'échoue pas dur
            app.logger.warning("mqtt publish KO %s: %s", target, e)
            return jsonify({"ok": False, "transport": "mqtt", "topic": target, "error": str(e)[:80]})
    if scheme == "cap":
        from intent_relay import cap_relay
        res = cap_relay(target)
        return jsonify(res), res.pop("code", 200)
    if scheme == "qr":
        # rail lifeos_question : qr:<question_atom_id>/<answer> -> POST /api/ack.
        # Réponse honnête (acks véridiques) : ok SEULEMENT si l'ingest a accusé.
        qid, _, answer = target.partition("/")
        if not qid.isdigit() or not answer:
            return jsonify({"ok": False, "error": "qr:<id>/<answer> attendu"}), 400
        body = json.dumps({"question_atom_id": int(qid), "answer": answer,
                           "channel": "hub"}).encode("utf-8")
        req = urllib.request.Request(f"{LIFEOS_INGEST}/api/ack", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=6) as r:
                res = json.loads(r.read().decode("utf-8"))
            return jsonify({"ok": True, "transport": "qr", **res})
        except urllib.error.HTTPError as e:
            return jsonify({"ok": False, "transport": "qr",
                            "error": f"ack refusé (http {e.code})"}), 502
        except Exception as e:
            return jsonify({"ok": False, "transport": "qr", "error": str(e)[:80]}), 502
    return jsonify({"ok": False, "error": f"scheme non géré: {scheme}"}), 400


@app.post("/api/jarvis/chat")
def api_jarvis_chat():
    """Proxy hub -> Jarvis chat (Jarvis exige X-API-Key, que le hub ajoute lui-même).
    14/11 : le port :5086 n'est PAS derrière SSO → le hub vérifie lui-même la session."""
    from jarvis_proxy import jarvis_chat
    if not _acteur("jarvis"):
        return _probleme(*_REFUS_ACTEUR)
    body = request.get_json(force=True, silent=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        return jsonify({"error": "text required"}), 400
    sid = (body.get("session_id") or "hub-web")[:64]
    payload = {"session_id": sid, "text": text}
    res = jarvis_chat("POST", "chat", body=payload)
    return jsonify(res), 200 if "reply_fr" in res else res.get("code", 502)


@app.get("/api/jarvis/chat/history")
def api_jarvis_chat_history():
    from urllib.parse import urlencode
    from jarvis_proxy import jarvis_chat
    if not _acteur("jarvis"):                         # l'historique = les conversations du propriétaire
        return _probleme(*_REFUS_ACTEUR)
    sid =(request.args.get("session_id") or "hub-web")[:64]
    q = urlencode({"session_id": sid, "limit": 20})
    res = jarvis_chat("GET", "chat/history", query=q)
    return jsonify(res), 200 if "turns" in res else res.get("code", 502)


@app.get("/health")
def health():
    # Liveness LÉGER : l'app répond = vivante. PAS de collect() (fetch réseau ~6 s avec les patois
    # rnr-ops/sante → dépassait le timeout=4s du healthcheck → unhealthy). La validité grammaticale
    # du contenu se vérifie via /api/cards (qui renvoie 500 si la garde échoue).
    return {"status": "ok",
            "grammar_version": GRAMMAR["meta"]["grammar_version"],
            "sources": list(ADAPTERS)}


@app.get("/")
def index():
    return render_template_string(INDEX, grammar_version=GRAMMAR["meta"]["grammar_version"])


INDEX = """<!DOCTYPE html><html lang=fr data-theme=light><head>
<meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Koiné · hub</title>
<meta name=theme-color content="#0d0f12">
<link rel=stylesheet href="/static/mln-tokens.css">
<link rel=stylesheet href="/static/hub.css">
</head><body>
<div class=wrap>
  <header class=top>
    <h1>Koiné <small>hub · grammaire {{grammar_version}}</small></h1>
    <button class=toggle id=theme>clair / sombre</button>
  </header>
  <div id=grid class=cols></div>
</div>
<nav class=bar id=bar aria-label="Sections MLN"></nav>
<script src="/static/mln-chat.js"></script>
<script src="/static/mln-cards.js"></script>
<script src="/static/hub.js"></script>
</body></html>"""


VUE = """<!DOCTYPE html><html lang=fr data-theme=dark><head>
<meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name=apple-mobile-web-app-capable content=yes>
<meta name=apple-mobile-web-app-status-bar-style content=black-translucent>
<title>Koiné · {{surface}}</title>
<meta name=theme-color content="#0d0f12">
<link rel=stylesheet href="/static/mln-tokens.css">
<link rel=stylesheet href="/static/hub.css">
<link rel=stylesheet href="/static/vue.css">
</head><body class=surface data-surface="{{surface}}">
<header class=v-top>
  <div class=v-heure id=heure>--:--</div>
  <div class=v-date id=date></div>
  <div class=v-qui id=qui aria-live=polite></div>
</header>
<main id=flux class=v-flux></main>
<footer class=v-pied id=pied></footer>
<script src="/static/mln-cards.js"></script>
<script src="/static/vue.js"></script>
</body></html>"""


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5090")))
