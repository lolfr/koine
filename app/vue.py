"""vue.py — la VUE PAR SURFACE (lot L2 du cadrage multi-utilisateur, 14/11/2026).

Une surface (iPad mural, écran Argos…) ne choisit PAS ce qu'elle a le droit de voir : elle
demande `/api/vue/<surface>` et le hub filtre CÔTÉ SERVEUR selon le niveau de qui la regarde.
Un écran qui recevrait tout et masquerait lui-même serait contourné par un onglet de
développeur ; un écran qui déclarerait son niveau aussi.

    portée d'une carte    niveau requis        qui
    public                1 (quelqu'un)        tout le monde
    perso                 2 (sujet reconnu)    seulement `pour` == sujet
    prive                 3 (sujet validé)     seulement `pour` == sujet

FAIL-CLOSED partout :
  - carte sans portée                 → privée et sans propriétaire → jamais montrée ;
  - perso/prive sans `pour`           → jamais montrée ;
  - sujet absent du registre exporté  → plafonné à 1 ;
  - registre exporté absent           → tout le monde plafonné à 1 ;
  - message de niveau périmé          → ignoré (un juge mort ne doit pas laisser N3 retenu).

Niveau d'une surface :
  1. Argos : `lifeos/vision/<nœud>/niveau` (retenu, republié toutes les 30 s) — si frais ;
  2. sinon le REPLI déclaré : `fixe` (niveau_repli, défaut 1) ou `coeos` (voir niveau_coeos).
Le repli ne monte JAMAIS au niveau 3 : sans preuve de vivacité ni de « lui seul », pas de privé.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

PORTEES = {"public": 1, "perso": 2, "prive": 3}       # portée → niveau requis
ID_SUJET = re.compile(r"^[a-z][a-z0-9_]{1,31}$")      # même règle que mln-registre sujets
NIVEAU_FRAICHEUR_S = 90                               # le juge republie toutes les 30 s
REPLI_PLAFOND = 2                                     # le repli ne donne jamais le privé

VUE_PATH = Path(os.getenv("KOINE_VUE", str(Path(__file__).resolve().parent.parent / "vue" / "vue.yaml")))
SUJETS_PATH = os.getenv("KOINE_SUJETS", "")           # JSON de `mln-registre sujets export`
COEOS_URL = os.getenv("COEOS_URL", "http://localhost:5008")


# ─────────────────────────── configuration ───────────────────────────

def charger_vue(path: Path = None) -> dict:
    """vue.yaml : surfaces + portée des cartes d'adaptateurs. Illisible → aucune surface."""
    try:
        return yaml.safe_load((path or VUE_PATH).read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def charger_sujets(path: str = None) -> dict | None:
    """Export du registre des personnes. None = absent (→ tout le monde plafonné à 1)."""
    p = path if path is not None else SUJETS_PATH
    if not p:
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            return (json.load(fh) or {}).get("sujets") or {}
    except Exception:
        return None


# ─────────────────────────── classement des cartes ───────────────────────────

def classer(cards: list[dict], regles: dict) -> list[dict]:
    """Pose portee/pour sur les cartes qui n'en ont pas, d'après `adaptateurs:` de vue.yaml
    (clé = préfixe d'id, le plus long gagne). Les patois portent déjà les leurs."""
    prefixes = sorted((regles or {}).items(), key=lambda kv: len(kv[0]), reverse=True)
    out = []
    for c in cards:
        if "portee" not in c:
            for pref, r in prefixes:
                if c.get("id", "").startswith(pref):
                    c = {**c, "portee": r.get("portee")}
                    if r.get("pour"):
                        c["pour"] = r["pour"]
                    break
        out.append(c)
    return out


def visible(card: dict, niveau: int, sujet: str | None) -> bool:
    portee = card.get("portee")
    requis = PORTEES.get(portee)
    if requis is None:                      # sans portée ou inconnue : fail-closed
        return False
    if niveau < requis:
        return False
    if portee == "public":
        return True
    return bool(sujet) and card.get("pour") == sujet


def filtrer(cards: list[dict], niveau: int, sujet: str | None) -> list[dict]:
    """Cartes autorisées, en retirant les champs de classement (la surface n'a pas à savoir
    POURQUOI une carte est là, ni à qui appartiennent celles qu'elle ne voit pas)."""
    return [{k: v for k, v in c.items() if k not in ("portee", "pour")}
            for c in cards if visible(c, niveau, sujet)]


def profil(cards: list[dict], surface: dict) -> list[dict]:
    """Profil éditorial d'une surface (décision Laurent 14/11 : pas de voix `infra` sur l'iPad du
    salon — un écran partagé montre la maison, pas son administration).
    `voix` absent = toutes ; `exceptions` = préfixes d'id montrés quelle que soit leur voix (la
    voix `infra` porte AUSSI les appareils de la maison, comme la Sync Box)."""
    voix = surface.get("voix")
    if not voix:
        return cards
    exceptions = tuple(surface.get("exceptions") or ())
    return [c for c in cards
            if c.get("source") in voix or (exceptions and c.get("id", "").startswith(exceptions))]


# ─────────────────────────── niveau d'une surface ───────────────────────────

@dataclass
class Niveau:
    niveau: int
    sujet: str | None
    origine: str                            # argos | repli-fixe | repli-coeos
    notes: list = field(default_factory=list)


def plafonner(n: Niveau, sujets: dict | None) -> Niveau:
    """Applique le plafond du registre. Sujet inconnu ou registre absent → 1."""
    if n.niveau <= 1:
        return Niveau(n.niveau, None, n.origine, n.notes)
    if sujets is None:
        return Niveau(1, None, n.origine, n.notes + ["registre des sujets absent : plafond 1"])
    s = sujets.get(n.sujet or "")
    if not s:
        return Niveau(1, None, n.origine, n.notes + [f"sujet inconnu du registre : plafond 1"])
    plafond = s.get("niveau_max")
    plafond = plafond if isinstance(plafond, int) else 1
    if n.niveau > plafond:
        sujet = n.sujet if plafond >= 2 else None
        return Niveau(plafond, sujet, n.origine, n.notes + [f"plafonné à {plafond} par le registre"])
    return n


def lire_message_niveau(msg: dict | None, maintenant: float = None) -> Niveau | None:
    """Message retenu du juge Argos → Niveau, ou None s'il est absent, invalide ou PÉRIMÉ."""
    if not isinstance(msg, dict):
        return None
    n, ts = msg.get("niveau"), msg.get("ts")
    if not isinstance(n, int) or not 0 <= n <= 3 or not ts:
        return None
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    if (maintenant if maintenant is not None else time.time()) - t > NIVEAU_FRAICHEUR_S:
        return None
    sujet = msg.get("sujet")
    if n >= 2 and not (isinstance(sujet, str) and ID_SUJET.match(sujet)):
        n, sujet = 1, None                  # niveau 2 « à plusieurs connus » : pas de sujet → public
    return Niveau(n, sujet if n >= 2 else None, "argos")


def niveau_coeos(presences: dict, sujets: dict | None) -> Niveau:
    """Repli `coeos` (sans capteur devant l'écran) :
    niveau 2 pour UN occupant SEUL à la maison — tous les autres sujets suivis par Cœos (invité
    compris) doivent être `away`, pas `unknown`. Sinon niveau 1 si quelqu'un est là, 0 sinon.
    Ce n'est PAS « il regarde l'écran » : c'est « il n'y a que lui dans l'appartement »."""
    if sujets is None:
        return Niveau(1, None, "repli-coeos", ["registre des sujets absent"])
    suivis = [s for s, d in sujets.items() if "coeos" in (d.get("connu_de") or [])]
    if not suivis:
        return Niveau(1, None, "repli-coeos", ["aucun sujet suivi par coeos"])
    zones = {s: (presences.get(s) or {}).get("zone") for s in suivis}
    if any(z is None for z in zones.values()):
        manquants = sorted(s for s, z in zones.items() if z is None)
        return Niveau(1, None, "repli-coeos", [f"présence illisible : {', '.join(manquants)}"])
    presents = [s for s, z in zones.items() if z not in ("away", "unknown")]
    incertains = [s for s, z in zones.items() if z == "unknown"]
    if not presents and not incertains:
        return Niveau(0, None, "repli-coeos")
    if len(presents) == 1 and not incertains and sujets[presents[0]].get("role") == "occupant":
        return Niveau(2, presents[0], "repli-coeos")
    return Niveau(1, None, "repli-coeos")


def lire_presences_coeos(sujets: dict, timeout: float = 3) -> dict:
    out = {}
    for s, d in (sujets or {}).items():
        if "coeos" not in (d.get("connu_de") or []):
            continue
        try:
            with urllib.request.urlopen(f"{COEOS_URL}/api/presence/{s}", timeout=timeout) as r:
                out[s] = json.loads(r.read().decode("utf-8"))
        except Exception:
            out[s] = None
    return out


def lire_niveau_mqtt(noeud: str, timeout: float = 1.5) -> dict | None:
    """Lit le message RETENU `lifeos/vision/<nœud>/niveau` (abonnement éclair). Broker configuré
    par VISION_MQTT_* ; non configuré → None (la surface passe en repli)."""
    hote = os.getenv("VISION_MQTT_HOST")
    if not hote:
        return None
    try:
        import paho.mqtt.client as mqtt
    except Exception:
        return None
    recu = {}
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mln-hub-vue-{os.getpid()}")
    if os.getenv("VISION_MQTT_CA"):
        c.tls_set(ca_certs=os.getenv("VISION_MQTT_CA"), certfile=os.getenv("VISION_MQTT_CERT"),
                  keyfile=os.getenv("VISION_MQTT_KEY"))
    topic = f"lifeos/vision/{noeud}/niveau"
    c.on_connect = lambda cl, *_: cl.subscribe(topic, qos=1)
    def on_message(cl, _u, m):
        try:
            recu["msg"] = json.loads(m.payload.decode("utf-8"))
        except ValueError:
            recu["msg"] = None
    c.on_message = on_message
    try:
        c.connect(hote, int(os.getenv("VISION_MQTT_PORT", "8884")), keepalive=5)
        fin = time.time() + timeout
        while "msg" not in recu and time.time() < fin:
            c.loop(timeout=0.1)
        c.disconnect()
    except Exception:
        return None
    return recu.get("msg")


def resoudre_niveau(surface: dict, sujets: dict | None, lire_mqtt=None, lire_coeos=None) -> Niveau:
    # lecteurs résolus À L'APPEL (et non liés à la définition) : injectables en test.
    lire_mqtt = lire_mqtt or lire_niveau_mqtt
    lire_coeos = lire_coeos or lire_presences_coeos
    noeud = surface.get("noeud_vision")
    n = lire_message_niveau(lire_mqtt(noeud)) if noeud else None
    if n is None:
        if surface.get("repli") == "coeos":
            n = niveau_coeos(lire_coeos(sujets or {}), sujets)
        else:
            nr = surface.get("niveau_repli", 1)
            n = Niveau(nr if nr in (0, 1) else 1, None, "repli-fixe")   # repli fixe : jamais personnel
        if n.niveau > REPLI_PLAFOND:
            n = Niveau(REPLI_PLAFOND, n.sujet, n.origine, n.notes)
    return plafonner(n, sujets)


# ─────────────────────────── authentification d'une surface ───────────────────────────

def jeton_valide(fourni: str | None, attendu: str | None) -> bool:
    if not fourni or not attendu:
        return False
    return hmac.compare_digest(fourni.encode(), attendu.encode())


def probleme(status: int, type_: str, title: str, detail: str, instance: str) -> tuple[dict, int]:
    """Corps RFC 9457 (§8quater). `detail` ne porte ni secret ni contenu personnel."""
    return ({"type": f"https://example.com/err/{type_}", "title": title, "status": status,
             "detail": detail, "instance": instance}, status)
