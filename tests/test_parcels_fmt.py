from datetime import datetime
from parcels_fmt import carrier_label, clean_desc, fr_date, CARRIER_NAME


def test_carrier_label_known_and_unknown():
    assert carrier_label("chrono") == "Chronopost"
    assert carrier_label("lp") == "Colissimo"
    assert carrier_label("amzlfr") == "Amazon"
    assert carrier_label("wtf") == "Wtf"      # inconnu -> title-case du code
    assert carrier_label("UPS") == "UPS"      # 19/10 : libellé lu dans le mail, casse libre
    assert carrier_label("DHL") == "DHL"
    assert carrier_label("") == ""
    assert set(CARRIER_NAME) >= {"chrono", "lp", "amzlfr", "ups", "dhl", "fedex", "aliex"}


def test_clean_desc_strips_carrier_prefix_and_trailing_tracking():
    assert clean_desc("Chronopost | Votre colis est en chemin 05308083") == "Votre colis est en chemin"
    assert clean_desc("Temu | Order shipped and Colissimo tracking num") == "Order shipped and Colissimo tracking num"
    assert clean_desc("") == "Colis"
    # troncature avec ellipse + tracking partiel + double espace (cas réel)
    assert clean_desc("Chronopost | Votre colis  est en chemin 053080832…") == "Votre colis est en chemin"
    # ellipse retirée mais specs produit gardées (pas de strip du token court)
    assert clean_desc("SwitchBot RGBICWW Plafonnier LED 30cm, 2000LM Pla…") == "SwitchBot RGBICWW Plafonnier LED 30cm, 2000LM Pla"
    assert clean_desc("   ") == "Colis"


def test_item_from_shipment_maps_mln_parcels_rows():
    # 19/10 : la carte lit mln-parcels (statuts nommés), plus le pont ParcelApp (codes 0-8).
    from parcels_fmt import item_from_shipment
    it = item_from_shipment({"tracking_number": "1Z999", "carrier_code": "ups",
                             "current_raw_status": "awaiting_pickup", "current_state": "en_cours",
                             "merchant": "Lego", "description": "1 BRICK 2X2"})
    assert (it["carrier"], it["title"], it["value"], it["severity"]) == ("UPS", "1 BRICK 2X2", "à retirer", "warn")
    assert item_from_shipment({"current_state": "livre"}) is None
    assert item_from_shipment({"current_state": "en_cours", "current_raw_status": "delivered"}) is None
    it = item_from_shipment({"tracking_number": "T1", "current_state": "en_cours",
                             "merchant": "Aliexpress", "description": None})
    assert (it["title"], it["value"], it["severity"]) == ("Aliexpress", "en route", "info")
    it = item_from_shipment({"current_state": "reporte", "current_raw_status": "exception", "merchant": "Ikea"})
    assert (it["value"], it["severity"]) == ("incident", "warn")


def test_fr_date_formats_readably():
    out = fr_date("2026-07-02 08:00:00")
    assert "2 juil." in out and "8 h" in out
    assert out.split()[0].endswith(".")
    wd = __import__("datetime").datetime(2026, 7, 2, 8, 0, 0).weekday()
    assert out.startswith(["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."][wd])
    assert fr_date("") == ""
    assert fr_date("pas une date") == ""
    assert "h" not in fr_date("2026-07-02 00:00:00")
