#!/usr/bin/env python3
# ============================================================
# MLN — validate.py · v0.2.0
# ============================================================
# Valide un flux de nœuds (cards / nav_sections) contre la grammaire.
#
# Principe : l'outil ne connaît AUCUNE valeur en dur. Sources, kinds,
# severities ET schemes d'intent sont lus dans mln-card.grammar.yaml.
# Ajouter une source ou un scheme = une ligne dans la grammaire ; le
# validateur suit tout seul.
#
# Usage CLI :
#   python3 validate.py flux.yaml
#   cat flux.yaml | python3 validate.py -
#   python3 validate.py flux.yaml --grammar autre.grammar.yaml
# Exit 0 si conforme, 1 si au moins une erreur (utilisable en pre-push).
#
# Importable :
#   from validate import validate_stream
#   errs, warns = validate_stream(data, grammar)
# ============================================================

import re
import sys
import argparse
from datetime import datetime

import yaml

# Invariant 1 : un nœud déclare du sens, pas de l'apparence.
# Ces clés trahissent une fuite de présentation dans la grammaire -> erreur.
FORBIDDEN = {"color", "colour", "tint", "glyph", "icon", "accent", "blur",
             "radius", "font", "theme", "platform", "css", "style", "px", "hex"}

# `pour` désigne une personne du registre (mln-registre sujets) : même forme d'identifiant.
_ID_SUJET = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


def load_vocab(grammar):
    """Construit le référentiel depuis la grammaire. Tout vient d'ici."""
    intents = grammar["vocab"]["intent"]
    # un intent "bare" s'écrit sans cible (ex: dismiss) ; les autres sont des schemes.
    schemes = {k for k, v in intents.items() if not (isinstance(v, dict) and v.get("bare"))}
    bares = {k for k, v in intents.items() if isinstance(v, dict) and v.get("bare")}
    return {
        "source":   set(grammar["vocab"]["source"]),
        "kind":     set(grammar["vocab"]["kind"]),
        "severity": set(grammar["vocab"]["severity"]),
        "schemes":  schemes,
        "bares":    bares,
        "portee":   set(grammar["vocab"].get("portee") or []),
    }


def _check_forbidden(node, path, errs):
    for k in node:
        if k.lower() in FORBIDDEN:
            errs.append(f"{path}: clé d'apparence interdite -> {k!r} (invariant 1)")


def _check_intent(intent, path, errs, vocab):
    if intent in vocab["bares"]:
        return
    if ":" not in intent:
        errs.append(f"{path}: intent sans scheme -> {intent!r}")
        return
    scheme = intent.split(":", 1)[0]
    if scheme not in vocab["schemes"]:
        errs.append(f"{path}: scheme d'intent inconnu -> {scheme!r}")


def check_card(c, vocab, path, errs, warns):
    _check_forbidden(c, path, errs)

    if c.get("source") not in vocab["source"]:
        errs.append(f"{path}: source invalide -> {c.get('source')!r}")
    if c.get("kind") not in vocab["kind"]:
        errs.append(f"{path}: kind invalide -> {c.get('kind')!r}")
    if c.get("severity", "info") not in vocab["severity"]:
        errs.append(f"{path}: severity invalide -> {c.get('severity')!r}")
    if not c.get("title"):
        errs.append(f"{path}: title manquant")

    kind = c.get("kind")
    if kind == "list":
        if not c.get("items"):
            errs.append(f"{path}: kind=list sans items")
        for i, sub in enumerate(c.get("items", [])):
            check_card(sub, vocab, f"{path}/items[{i}]", errs, warns)
    if kind == "action" and not c.get("actions"):
        warns.append(f"{path}: kind=action sans actions")

    if "ttl" in c and (not isinstance(c["ttl"], int) or c["ttl"] < 0):
        errs.append(f"{path}: ttl doit être un entier >= 0")
    if "confidence" in c:
        cf = c["confidence"]
        if not isinstance(cf, (int, float)) or not 0 <= cf <= 1:
            errs.append(f"{path}: confidence hors [0,1] -> {cf}")
    if "ts" in c:
        try:
            datetime.fromisoformat(str(c["ts"]))
        except ValueError:
            errs.append(f"{path}: ts non ISO -> {c['ts']!r}")

    # portée (v0.6.0) : une valeur INVALIDE est une erreur ; une ABSENCE n'est qu'un
    # avertissement — la vue par surface la traite comme privée (fail-closed), le flux du hub
    # ne change pas. Les sous-items héritent de la portée de leur carte.
    if "portee" in c and vocab.get("portee") and c["portee"] not in vocab["portee"]:
        errs.append(f"{path}: portee invalide -> {c['portee']!r}")
    if "pour" in c and not (isinstance(c["pour"], str) and _ID_SUJET.match(c["pour"])):
        errs.append(f"{path}: pour invalide -> {c['pour']!r}")
    if c.get("portee") in ("perso", "prive") and not c.get("pour"):
        warns.append(f"{path}: portee {c['portee']} sans pour -> jamais montrée sur une surface")

    for i, a in enumerate(c.get("actions", [])):
        ap = f"{path}/actions[{i}]"
        if "label" not in a:
            errs.append(f"{ap}: label manquant")
        if "intent" not in a:
            errs.append(f"{ap}: intent manquant")
        else:
            _check_intent(a["intent"], ap, errs, vocab)


def check_nav(s, vocab, path, errs, warns):
    _check_forbidden(s, path, errs)

    if not s.get("label"):
        errs.append(f"{path}: label manquant")
    if not s.get("link"):
        errs.append(f"{path}: link manquant")

    src = s.get("source", None)
    if src is not None and src not in vocab["source"]:
        errs.append(f"{path}: source invalide -> {src!r}")
    if "count" in s and (not isinstance(s["count"], int) or s["count"] < 0):
        errs.append(f"{path}: count doit être un entier >= 0")
    if "alert" in s and s["alert"] not in {"ok", "warn", "crit"}:
        errs.append(f"{path}: alert invalide -> {s['alert']!r}")


def validate_stream(data, grammar):
    """data = liste de cards, OU dict {cards:[...], nav_sections:[...]}.
       Retourne (errors, warnings)."""
    vocab = load_vocab(grammar)
    errs, warns = [], []
    if isinstance(data, list):
        cards, navs = data, []
    else:
        cards = data.get("cards", [])
        navs = data.get("nav_sections", data.get("nav", []))
    for c in cards:
        check_card(c, vocab, c.get("id", "?"), errs, warns)
    for s in navs:
        check_nav(s, vocab, s.get("id", "?"), errs, warns)
    return errs, warns


def _count(data):
    if isinstance(data, list):
        return len(data)
    return len(data.get("cards", [])) + len(data.get("nav_sections", data.get("nav", [])))


def main():
    ap = argparse.ArgumentParser(description="Valide des nœuds MLN contre la grammaire.")
    ap.add_argument("stream", help="fichier YAML/JSON de nœuds, ou '-' pour stdin")
    ap.add_argument("--grammar", default="mln-card.grammar.yaml")
    args = ap.parse_args()

    with open(args.grammar) as f:
        grammar = yaml.safe_load(f)
    raw = sys.stdin.read() if args.stream == "-" else open(args.stream).read()
    data = yaml.safe_load(raw)

    errs, warns = validate_stream(data, grammar)
    for w in warns:
        print(f"  WARN  {w}")
    for e in errs:
        print(f"  ERR   {e}")
    print(f"\n{_count(data)} nœud(s) · {len(errs)} erreur(s) · {len(warns)} avertissement(s)")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
