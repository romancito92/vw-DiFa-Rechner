"""Live-Vorschläge für die vorhandenen Streamlit-Textfelder."""

from bisect import bisect_left
from functools import lru_cache
from pathlib import Path

import streamlit as st

from location_candidates import (
    LocationResolutionError,
    get_de_postal_code_candidates,
    load_de_postal_code_index,
)


ADDRESS_FIELDS = ("a_start_address", "a_target_address", "b_start_address", "b_target_address")
POSTCODE_FIELDS = ("c_pickup_postal_code", "d_moeller_origin", "d_moeller_destination")


@lru_cache(maxsize=1)
def postal_directory():
    """Nur Beschriftungen ausliefern. Orts-PLZ vor Großempfängern anzeigen."""
    records = load_de_postal_code_index()
    labels = {}
    for rows in records.values():
        for row in rows:
            label = f"{row['postal_code']} {row['place_name']}"
            labels[label] = bool(row["accuracy"])
    return "\n".join(sorted(labels, key=lambda label: not labels[label]))


def _fold(text):
    return text.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")


@lru_cache(maxsize=1)
def _names():
    return sorted({_fold(label[6:]) for label in postal_directory().splitlines()})


def is_local_search(text):
    """Unfertige PLZ- und Ortssuchen beim Feldwechsel nicht an ORS senden."""
    if text.isascii() and text.isdigit() and len(text) < 5:
        return True
    names = _names()
    query = _fold(text)
    index = bisect_left(names, query)
    return index < len(names) and names[index].startswith(query)


def selected_place(text):
    """PLZ und Ort müssen zusammenpassen, auch bei mehreren Orten je PLZ."""
    code, _, place = text.strip().partition(" ")
    if not place or not code.isascii() or not code.isdigit() or len(code) != 5:
        return None
    try:
        candidates = get_de_postal_code_candidates(code)
    except LocationResolutionError:
        return None
    return next((c for c in candidates if c.locality.casefold() == place.strip().casefold()), None)


def postcode_value(text):
    """Direkte PLZ-Eingabe und bestätigte PLZ-Ort-Paare gleichermaßen erlauben."""
    text = text.strip()
    if text.isascii() and text.isdigit() and len(text) == 5:
        return text
    match = selected_place(text)
    return match.postal_code if match else ""


@lru_cache(maxsize=1)
def _component():
    assets = Path(__file__).with_name("assets")
    return st.components.v2.component(
        "vw_postal_autofill",
        js=(assets / "postal_autofill.js").read_text(encoding="utf-8"),
        css=(assets / "postal_autofill.css").read_text(encoding="utf-8"),
        html='<div id="vw-postal-list" role="listbox" aria-label="PLZ und Ort" popover="manual"></div>',
    )


def render_postal_autofill():
    """Ein gemeinsames Menü für alle Modi, damit die Ortsliste beim Wechsel gleich bleibt."""
    try:
        places = postal_directory()
    except LocationResolutionError:
        st.caption("PLZ-Vorschläge sind gerade nicht verfügbar.")
        return
    _component()(
        data={"addresses": ADDRESS_FIELDS, "postcodes": POSTCODE_FIELDS, "places": places},
        key="vw_postal", width=1, height=1, isolate_styles=False,
    )
