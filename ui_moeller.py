import streamlit as st

from config import get_ors_api_key
from location_candidates import LocationResolutionError, get_de_postal_code_candidates
from postal_autofill import selected_place
from ors_helpers import build_google_maps_directions_url, get_ors_distance_and_duration_robust
from logic_moeller import (
    APPOINTMENTS, CARRIERS, FLAT_FEES,
    Piece, TariffInputError, calculate_quote, measure_shipment,
)
from ui_helpers import format_eur


HERBORN = "Im Breiten Boden 3, 35745 Herborn-Hörbach, DE"
ROUTES = ("Selbstanlieferung in Herborn", "Abholung in Deutschland → Versandwerk Siegen",
          "Querversand / Direktzustellung zum Kunden", "Abholung in Deutschland → Partner Herborn")


def domestic_postcode(label, key):
    code = st.text_input(label, placeholder="PLZ oder Ort", key=key, autocomplete="off",
                         help="Für den Routenvorschlag. Bei bekannter Tarifentfernung optional.").strip()
    if not code:
        return None
    selected = selected_place(code)
    if selected:
        return selected
    if len(code) != 5 or not code.isascii() or not code.isdigit():
        raise TariffInputError(f"Bitte den Ort zur {label} aus der Liste wählen oder fünf Ziffern eingeben.")
    try:
        matches = get_de_postal_code_candidates(code)
    except LocationResolutionError as exc:
        raise TariffInputError(f"{label} ist in der Ortstabelle unbekannt. Bitte prüfen oder die PLZ "
                               "leeren und die bekannte Entfernung eintragen.") from exc
    if len(matches) > 1:
        return st.selectbox("Ort zur " + label, matches, key=key + "_place",
                            format_func=lambda candidate: candidate.display_label)
    st.caption(matches[0].display_label)
    return matches[0]


def read_route(office_address, *, by_table):
    route = st.selectbox("Transportweg", ROUTES, key="d_moeller_route")
    if by_table and route != ROUTES[0]:
        st.caption("Bei Abholung und Querversand kann der berechnete Möller-EK vom Rechnungspreis "
                   "abweichen. Bitte vor Angebotsabgabe prüfen.")
    if route == ROUTES[0]:
        origin = HERBORN
        st.caption(f"Einspeisung bei Spedition Kunz · {HERBORN}")
    else:
        origin = domestic_postcode("Abhol-PLZ", "d_moeller_origin")
    if route in (ROUTES[1], ROUTES[3]):
        destination = office_address if route == ROUTES[1] else HERBORN
        st.caption(f"Zustellung · {destination}")
    else:
        destination = domestic_postcode("Ziel-PLZ", "d_moeller_destination")
    if not by_table:
        return None
    # Auch manuell eingetragene Tarifkilometer gehören genau zu dieser Relation.
    identity = (route, origin, destination)
    if st.session_state.get("d_moeller_relation") != identity:
        st.session_state.pop("d_moeller_km", None)
        st.session_state["d_moeller_relation"] = identity
    if origin and destination:
        api_key = get_ors_api_key().value
        if api_key and st.button("Lkw-Strecke berechnen", key="d_moeller_ors"):
            try:
                km, _ = get_ors_distance_and_duration_robust(origin, destination, api_key, "driving-hgv")
                st.session_state["d_moeller_km"] = km
            except (ValueError, RuntimeError, OSError):
                st.warning("Die Route konnte nicht ermittelt werden. Bitte die Tarifkilometer eintragen.")
        st.link_button("Route in Google Maps prüfen", build_google_maps_directions_url(origin, destination))
    return st.number_input("Tarifentfernung (km)", min_value=0.01, value=None, key="d_moeller_km",
                           placeholder="Strecke oder Kilometer vom Beleg",
                           help="Bei Selbstanlieferung zählt die Strecke ab Herborn. PLZ-Routen sind Näherungen.")


def decimal_text(value, places=2):
    return f"{value:.{places}f}".rstrip("0").rstrip(".").replace(".", ",")


def read_piece(index):
    prefix = f"d_moeller_piece_{index}"
    st.markdown(f"**Packstückposition {index + 1}**")
    kind_col, qty_col = st.columns([2, 1])
    carrier = kind_col.selectbox("Ladungsträger", CARRIERS, key=prefix + "_carrier")
    count = qty_col.number_input("Anzahl gleicher Packstücke", 1, step=1, key=prefix + "_count")
    presets = {"Europalette": (120., 80.), "Halbpalette": (80., 60.), "Gitterbox": (120., 80.)}
    length, width = presets.get(carrier, (None, None))
    kg = st.number_input("Bruttogewicht je Packstück (kg)", min_value=0.01, value=None,
                         key=prefix + "_kg", placeholder="inkl. Ladungsträger")
    dim = st.columns(3)
    length = dim[0].number_input("Länge (cm)", min_value=0.01, value=length, key=f"{prefix}_{carrier}_l")
    width = dim[1].number_input("Breite (cm)", min_value=0.01, value=width, key=f"{prefix}_{carrier}_b")
    height = dim[2].number_input("Höhe (cm)", min_value=0.01, value=None, key=prefix + "_h",
                                 placeholder="175 laut Tarif", help="Ohne Höhenangabe rechnet Möller mit 175 cm.")
    return Piece(carrier, count, kg, length, width, height)


def read_moeller_inputs(diesel, office_address):
    st.markdown("**Möller · National 2026**")
    basis = st.selectbox("EK-Berechnung", ["Tariftabelle (Möller 2026)", "Bestätigte Festfracht"],
                         key="d_moeller_basis")
    fixed = basis == "Bestätigte Festfracht"
    km = read_route(office_address, by_table=not fixed)
    fixed_amount, fuel_terms = None, None
    if fixed:
        fixed_amount = st.number_input("Bestätigte Netto-Festfracht (€)", min_value=0.01, value=None,
                                       key="d_moeller_fixed_amount")
        fuel_terms = st.radio("Dieselvereinbarung zur Festfracht", ["Zuzüglich Diesel", "Diesel bereits enthalten"],
                              index=None, key="d_moeller_fuel_terms", horizontal=True)
    st.caption(f"Dieselzuschlag laut Preiseinstellungen · {decimal_text(diesel)} % auf die Fracht")
    groups = st.session_state.get("d_moeller_groups", 1)
    pieces = [read_piece(i) for i in range(groups)]
    actions = st.columns(2)
    if actions[0].button("Position hinzufügen", key="d_moeller_add"):
        st.session_state["d_moeller_groups"] = groups + 1
        st.rerun()
    if groups > 1 and actions[1].button("Letzte Position entfernen", key="d_moeller_remove"):
        st.session_state["d_moeller_groups"] = groups - 1
        st.rerun()
    liftgate = st.checkbox("Hebebühne erforderlich", key="d_moeller_liftgate")
    st.caption("Die Packstücke müssen staplerfähig oder durch eine Person abtragbar sowie "
               "bündig und transportsicher gepackt sein.")
    side_loading = st.checkbox("Seitliche Be- oder Entladung erforderlich", key="d_moeller_side_loading")
    side_agreed = False
    if side_loading:
        side_agreed = st.checkbox("Seitliche Be- und Entladung mit Möller abgestimmt", key="d_moeller_side_agreed")

    with st.expander("Nebenkosten und Zusatzleistungen"):
        fees = st.multiselect("Nebengebühren je Sendung", tuple(FLAT_FEES), key="d_moeller_fees",
                              format_func=lambda name: f"{name} · {format_eur(FLAT_FEES[name])}")
        appointment = st.selectbox("Terminoption", APPOINTMENTS, key="d_moeller_appointment")
        if appointment == "Fixtermin":
            st.caption("Zustellung am vereinbarten Tag bei einer Laufzeit über 24 Stunden.")
        euros = sum(p.count for p in pieces if p.carrier == "Europalette")
        cages = sum(p.count for p in pieces if p.carrier == "Gitterbox")
        euro_exchange = st.number_input("Europaletten im Tausch", 0, euros, key="d_moeller_euro") if euros else 0
        cage_exchange = st.number_input("Gitterboxen im Tausch", 0, cages, key="d_moeller_cage") if cages else 0
        cod = st.number_input("Nachnahmebetrag (€)", min_value=0., step=10., key="d_moeller_cod")
        if cod >= 2500:
            st.caption("Ab 2.500 € ist ein Verrechnungsscheck erforderlich.")
        failed_pickup = st.checkbox("Eine vergebliche Abholung zusätzlich", key="d_moeller_failed")
        redelivery = st.checkbox("Eine erneute Zustellung zusätzlich", key="d_moeller_repeat")
        insured = st.checkbox("Transportversicherung", key="d_moeller_insured")
        value, theft = None, False
        if insured:
            value = st.number_input("Warenwert (€)", min_value=0.01, value=None, key="d_moeller_value")
            theft = st.checkbox("Diebstahlgefährdete Ware oder besonderes Gut", key="d_moeller_theft")
            st.caption("Normale Kaufmannsgüter · 500 € Selbstbeteiligung. "
                       "Prämie 2,98 € und Bearbeitung 25 €, jeweils zzgl. 19 % Versicherungssteuer.")
        on_request = st.multiselect("Leistungen auf Anfrage oder nach Aufwand",
                                    ["Inseltransport", "Wartezeit", "Rücktransport / Umverfügung",
                                     "Abweichende Ladebedingungen"], key="d_moeller_request")
    if on_request or theft:
        reasons = on_request + (["Versicherung für besonderes Gut"] if theft else [])
        raise TariffInputError(f"Bitte Möller zu folgenden Leistungen anfragen: {', '.join(reasons)}.")
    shipment = measure_shipment(pieces, liftgate)
    height_registered = False
    if shipment.tallest >= 220:
        st.warning("Ab 220 cm Höhe benötigt Möller vorab eine schriftliche Anmeldung.")
        height_registered = st.checkbox("Sendung bei Möller schriftlich angemeldet", key="d_moeller_height_registered")
    if insured and value is None:
        raise TariffInputError("Bitte den Warenwert für die Versicherung eingeben.")
    if fixed and (fixed_amount is None or fuel_terms is None):
        raise TariffInputError("Bitte Festfracht und zugehörige Dieselvereinbarung angeben.")
    quote = calculate_quote(shipment, km, diesel, fees=fees, appointment=appointment,
                            euro_exchange=euro_exchange, cage_exchange=cage_exchange, cash_on_delivery=cod,
                            insurance_value=value, failed_pickup=failed_pickup, redelivery=redelivery,
                            fixed_freight=fixed_amount, diesel_included=fuel_terms == "Diesel bereits enthalten",
                            side_loading=side_loading,
                            side_loading_agreed=side_agreed, height_registered=height_registered)
    return shipment, quote


def render_moeller_costs(shipment, quote):
    st.metric("Einkaufspreis Möller netto", format_eur(quote["total"]))
    if quote["km_band"] is not None:
        st.caption(f"Tarifstufe bis {quote['km_band']} km und bis {quote['kg_band']} kg · Lkw-Maut inklusive")
    else:
        st.caption("Individuelle Festfracht für diesen Auftrag")
    with st.expander("Möller-EK im Detail", expanded=True):
        for name, amount in quote["freight"].items():
            st.write(f"{name} · **{format_eur(amount)}**")
        if quote["diesel_basis"]:
            st.write(f"Diesel ({decimal_text(quote['diesel_pct'])} % auf {format_eur(quote['diesel_basis'])}) "
                     f"· **{format_eur(quote['diesel_fee'])}**")
        else:
            st.write("Diesel in der Festfracht enthalten")
        for name, amount in quote["extras"].items():
            st.write(f"{name} · **{format_eur(amount)}**")
        st.caption(f"Bruttogewicht {decimal_text(shipment.actual)} kg · "
                   f"Frachtpflichtiges Gewicht {decimal_text(quote['chargeable'], 3)} kg · "
                   f"{decimal_text(shipment.volume, 3)} m³ · {decimal_text(shipment.ldm, 3)} ldm")
