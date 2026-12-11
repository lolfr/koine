"""parcels_fmt.py — helpers purs pour la carte Colis (libellés carrier, nettoyage
description, date FR). Aucune dépendance flask/secrets → testable en .venv."""
import re
from datetime import datetime

CARRIER_NAME = {
    "chrono": "Chronopost", "lp": "Colissimo", "amzlfr": "Amazon",
    "ups": "UPS", "dhl": "DHL", "fedex": "FedEx", "aliex": "AliExpress",
}

# 19/10 : la carte Colis lit mln-parcels (`/api/parcels`, :5103) et non plus le pont ParcelApp
# (:5082, mort depuis le 26/07). Une ligne = une EXPÉDITION active : tracking_number,
# carrier_code, current_raw_status (vocabulaire ParcelApp), current_state (en_cours | reporte |
# livre), merchant, description (= product_summary de la commande).
STATUS_FR = {
    "in_transit": "en transit", "awaiting_pickup": "à retirer", "out_for_delivery": "en livraison",
    "not_found": "introuvable", "failed_attempt": "échec de livraison", "exception": "incident",
    "awaiting_carrier": "pris en charge", "frozen": "gelé", "delivered": "livré",
}
WARN_STATUSES = {"awaiting_pickup", "failed_attempt", "exception"}   # action requise
STATE_FR = {"en_cours": "en route", "reporte": "incident", "livre": "livré"}

_JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
_MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
         "juil.", "août", "sept.", "oct.", "nov.", "déc."]
_TRACK_TAIL = re.compile(r"\s+[A-Z0-9]{8,}\s*$")
_ELLIPSIS = re.compile(r"(?:…|\.{2,})\s*$")   # troncature en fin : … ou ...


def carrier_label(code):
    code = (code or "").strip()
    # 19/10 : mln-parcels porte parfois le libellé lu dans le mail (« UPS », « DHL ») plutôt
    # que le code ParcelApp → recherche insensible à la casse, sinon « Ups ».
    return CARRIER_NAME.get(code.lower(), code.title())


def clean_desc(s):
    """Description lisible : retire le préfixe transporteur et un token de
    tracking en fin. Repli Colis si vide."""
    s = (s or "").strip()
    if "|" in s:
        s = s.rsplit("|", 1)[-1].strip()
    s = _ELLIPSIS.sub("", s).strip()      # retire la troncature … / ... AVANT le tracking
    s = _TRACK_TAIL.sub("", s).strip()    # retire un token de tracking en fin
    s = re.sub(r"\s{2,}", " ", s)         # espaces multiples -> simple
    return s or "Colis"


def item_from_shipment(p, idx=0):
    """Une ligne `/api/parcels` de mln-parcels → un item de carte, ou None s'il n'y a rien à
    montrer (livré). Titre = produit, sinon marchand, sinon « Colis »."""
    state = (p.get("current_state") or "").strip()
    raw = (p.get("current_raw_status") or "").strip()
    if state == "livre" or raw == "delivered":
        return None
    desc = (p.get("description") or "").strip()
    name = clean_desc(desc) if desc else (p.get("merchant") or "Colis")
    warn = state == "reporte" or raw in WARN_STATUSES
    return {
        "id": f"external.parcel.{p.get('tracking_number') or idx}",
        "source": "external", "kind": "status",
        "severity": "warn" if warn else "info",
        "carrier": carrier_label(p.get("carrier_code")),   # nom transporteur (gras côté front)
        "title": str(name)[:48],
        "value": STATUS_FR.get(raw) or STATE_FR.get(state) or raw or state or "en route",
        "detail": "",
    }


def fr_date(iso):
    """'2026-07-02 08:00:00' -> 'mer. 2 juil. · 8 h'. '' si non parsable. Heure omise si 00:00."""
    iso = (iso or "").strip()
    if not iso:
        return ""
    dt = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(iso, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return ""
    out = f"{_JOURS[dt.weekday()]} {dt.day} {_MOIS[dt.month - 1]}"
    if dt.hour or dt.minute:
        out += f" · {dt.hour} h" + (f" {dt.minute:02d}" if dt.minute else "")
    return out
