"""
Fixed values for the voice sentences. The spoken text must not change from day to day, so the
customer names that the linked v1.0 samples take from day-dependent fixtures are fixed here to
demo customers that the seed always creates (seed_demo.py uses a fixed random seed for names).

CUSTOMER: placeholder -> fixed name, per sentence.
CANCEL: appointment fixture -> fixed customer; the run makes sure that customer has exactly one
active appointment tomorrow ("yarınki randevu"), adding one if needed (removed at the end).
"""

CUSTOMER: dict[str, dict[str, str]] = {
    "V01": {"fx.loyal_1.name": "Ece Sevim"},
    "V02": {"fx.loyal_3.name": "Gizem Karaca"},
    "V03": {"fx.regular_1.name": "Cansu Yüce"},
    "V04": {"fx.loyal_3.name": "Deniz Ekinci"},
    "V12": {"fx.loyal_1.name": "Lale Arıkan"},
    "V13": {"fx.loyal_2.name": "Kübra Çınar"},
    "V20": {"fx.loyal_1.name": "Berrin Yalçın"},
}

CANCEL: dict[str, dict[str, str]] = {
    "V17": {"fixture": "cancel_1", "customer": "Oya Mutlu"},
    "V18": {"fixture": "cancel_3", "customer": "Hande Doğan"},
}
