"""garde.py — qui a le droit d'AGIR par le hub (14/11/2026, piste 1 de la revue d'exposition).

Le reverse proxy n'impose la passkey (SSO) que sur le nom public du hub (hub.example.com). Le port
publié du conteneur, lui, est joignable sans SSO par le LAN, le VPN et tout conteneur voisin. Deux
familles de routes y agissaient au nom du propriétaire sans rien demander :
  - /api/jarvis/chat (+ history) : le hub ajoute LUI-MÊME la clé de Jarvis ;
  - /api/intent : qr: (répondre en son nom), cap: (valider ses actions), mqtt: (Sync Box).

Règle :
  - une SESSION SSO VÉRIFIÉE par le hub lui-même (pas un en-tête) : il soumet le cookie `mln_sso`
    reçu au même contrôle que Traefik (`webauthn-api /forward-auth`), avec l'hôte du hub ;
    un `X-Auth-User` forgé sur :5086 ne vaut rien, seul le cookie signé compte ;
  - l'utilisateur doit figurer dans KOINE_ACTEURS (déclaré au compose) — vide = personne ;
  - une SURFACE (jeton Bearer de vue.yaml) peut publier `mqtt:` et rien d'autre : pas de `qr:`
    ni de `cap:`, qui agissent au nom de quelqu'un.
FAIL-CLOSED : webauthn injoignable, réponse inattendue, cookie absent → refus.

SERVICES (décision du 14/11 : « un jeton par service ») : un service appelant (le board…)
présente SON jeton, déclaré dans vue.yaml `services:` avec `agit_pour` (une personne, qui doit
être dans KOINE_ACTEURS) et `peut` (intent, jarvis). Pas de relais de la session de l'utilisateur.

Ce module ne ferme PAS la lecture (/api/feed) : c'est un chantier séparé (ne plus publier le
port, tout faire passer par le reverse proxy).
"""
from __future__ import annotations

import hashlib
import os
import time
import urllib.error
import urllib.request

FORWARD_AUTH = os.getenv("SSO_FORWARD_AUTH", "http://webauthn-api:5010/forward-auth")
HOTE_HUB = os.getenv("SSO_HOTE_HUB", "hub.example.com")    # l'hôte dont on vérifie le droit
COOKIE = "mln_sso"
CACHE_S = 60                                                   # positif seulement
_cache: dict[str, tuple[str, float]] = {}


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """forward-auth répond 302 vers la page de login quand la session est invalide : on ne la
    suit pas (urllib le ferait par défaut et finirait sur une page 200 → faux positif)."""
    def redirect_request(self, *a, **k):
        return None


_ouvreur = urllib.request.build_opener(_SansRedirection)


def acteurs() -> set[str]:
    return {a.strip() for a in os.getenv("KOINE_ACTEURS", "").split(",") if a.strip()}


def session_sso(cookie: str | None, timeout: float = 4) -> str | None:
    """Cookie `mln_sso` → identifiant vérifié par webauthn, ou None."""
    if not cookie:
        return None
    cle = hashlib.sha256(cookie.encode()).hexdigest()
    hit = _cache.get(cle)
    if hit and hit[1] > time.time():
        return hit[0]
    req = urllib.request.Request(FORWARD_AUTH, headers={
        "Cookie": f"{COOKIE}={cookie}", "X-Forwarded-Host": HOTE_HUB,
        "X-Forwarded-Proto": "https", "X-Forwarded-Uri": "/", "Accept": "application/json"})
    try:
        with _ouvreur.open(req, timeout=timeout) as r:
            uid = r.headers.get("X-Auth-User") if r.status == 200 else None
    except (urllib.error.URLError, OSError, ValueError):
        return None                                            # 302/403/injoignable : refus
    if uid:
        _cache[cle] = (uid, time.time() + CACHE_S)
    return uid or None


def acteur_verifie(cookie: str | None) -> str | None:
    """Identifiant SSO vérifié ET déclaré dans KOINE_ACTEURS, sinon None."""
    uid = session_sso(cookie)
    return uid if uid and uid in acteurs() else None


SCHEMES_SURFACE = {"mqtt"}                                     # une surface ne parle au nom de personne
