from pathlib import Path
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

from auth_helpers import (
    get_oidc_configuration_error,
    get_user_display_name,
    get_user_email,
    get_user_role,
    is_logged_in,
    is_user_authorized,
    login_button_label,
    render_access_denied,
)

from config import (
    RATE_TABLE,
    ORS_PROFILE_LABELS,
    VEHICLE_TO_ORS_PROFILE,
    ORS_PROFILE_TO_VEHICLE,
    TANKERKOENIG_DEFAULT_LOCATION,
    TANKERKOENIG_DEFAULT_RADIUS_KM,
    get_auth_settings,
    get_ors_api_key,
    get_tankerkoenig_api_key,
)
from logging_helpers import configure_app_logger
from postal_autofill import is_local_search, postcode_value, render_postal_autofill, selected_place
from location_candidates import (
    LocationCandidate,
    LocationResolutionError,
    build_route_segment_label,
)
from ors_helpers import (
    build_google_maps_directions_url,
    build_ors_failure_feedback,
    get_location_candidates,
    get_ors_distance_and_duration_robust,
)
from tankerkoenig_helpers import get_nearby_diesel_price
from ui_helpers import (
    format_eur,
    format_eur_per_km,
    format_duration_compact,
    render_app_styles,
    render_confidence_box,
    render_case_c_recommendation,
    render_copy_text_button,
    build_case_c_offer_text,
    build_case_c_price_rows,
    build_case_c_price_bullets,
    render_case_c_plausibility_checks,
    render_case_c_carrier_header,
    render_icon_toggle,
    render_method_card,
    render_recommendation_card,
)
from logic_direct import (
    CASE_B_FACTORS,
    case_b_can_offer,
    case_b_target_price,
    build_case_a_preview,
    get_distance_class,
    calculate_case_a,
    calculate_case_b_ek,
    calculate_case_b_table,
    round_down_to_odd_price,
)
from logic_parcel import (
    load_parcel_config,
    get_piece_metrics,
    determine_pickup_area,
    evaluate_shipment_eligibility,
    evaluate_carrier_eligibility,
    calculate_case_c_tariff,
)
from pricing_config import (
    PricingConfigError,
    case_a_hourly_rate,
    load_pricing_config,
    moeller_diesel_pct,
    save_pricing_config,
)
from logic_moeller import TariffInputError
from ui_moeller import read_moeller_inputs, render_moeller_costs


A_CONSUMPTION_PRESETS = {
    "Standard/manuell": 10.0,
    "Fiat Ducato L4H3": 8.5,
    "Sprinter lang": 10.0,
    "Koffersprinter": 14.0,
}
APP_TIMEZONE = ZoneInfo("Europe/Berlin")
A_MAIN_SITE_ADDRESS = "Heeserstraße 5, 57072 Siegen"







def render_login_gate():
    """Blocks access until a valid internal user is logged in."""
    auth_settings = get_auth_settings()

    if not is_logged_in():
        st.title("Versandwerk Preisrechner [intern]")
        st.caption("Interne Anwendung für Preisfindung im Versand- und Transportkontext.")
        st.info("Bitte mit Ihrem internen Versandwerk-Konto anmelden.")
        oidc_configuration_error = get_oidc_configuration_error()
        if oidc_configuration_error:
            st.error(oidc_configuration_error)
            st.caption("Ohne vollständige OIDC-Secrets bleibt die App aus Sicherheitsgründen gesperrt.")
            st.stop()

        if st.button(login_button_label(), key="auth_login_button", type="primary"):
            st.login(auth_settings.provider_key)
        st.stop()

    if not is_user_authorized():
        render_access_denied()
        st.stop()


def render_app_header():
    """Compact header with session and tariff information."""
    render_app_styles()
    left_col, right_col = st.columns([4, 1], vertical_alignment="center")
    with left_col:
        st.title("Preisrechner", anchor=False)
    with right_col:
        logo_path = Path(__file__).with_name("assets").joinpath("logo.png")
        if logo_path.exists():
            st.image(str(logo_path), width=185)

    role_label = "Admin" if get_user_role() == "admin" else "User"
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.caption(f"{get_user_display_name()} ({get_user_email()}) · {role_label}", width="content")
        try:
            meta = load_parcel_config().get("meta", {})
        except Exception:
            meta = {}
        if meta:
            version = meta.get("version", "-")
            date = f" · Stand {meta['tariff_date']}" if meta.get("tariff_date") else ""
            st.caption(f"Pakettarif v{version}{date}", width="content")
        if st.button("Abmelden", key="auth_logout_button", type="tertiary", icon=":material/logout:"):
            st.logout()
        render_postal_autofill()


def reset_calculation(mode):
    """Nur die Eingaben und Ergebnisse der aktiven Kalkulation zurücksetzen."""
    prefixes = ("b_", "b2_") if mode == "b" else (f"{mode}_",)
    version = st.session_state.get("c_form_version", 0)
    for key in list(st.session_state):
        if key.startswith(prefixes):
            del st.session_state[key]
    # Streamlit behält bei gleicher Widget-ID sonst den alten Wert im Browser.
    # Die übrigen Startwerte weisen die Formulare vor dem ersten Rendern zu.
    if mode in ("a", "b"):
        st.session_state[f"{mode}_start_address"] = ""
        st.session_state[f"{mode}_target_address"] = ""
    if mode == "b":
        st.session_state["b_target_margin"] = None
    elif mode == "c":
        st.session_state.update(
            c_form_version=version + 1, c_shipment_count=1, c_goods_value=0.0,
            c_services=[], c_exp_services=[], c_insurance_enabled=False,
            c_is_pallet=False, c_non_parcel=False, c_late_registration=False,
            c_late_pickup_required=False, c_self_dropoff_after_19=False,
        )
    elif mode == "d":
        st.session_state["d_product_type"] = None


def render_calculation_header(mode, title):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(title, anchor=False, width="content")
        st.button(
            "Neue Kalkulation", key=f"reset_{mode}", icon=":material/restart_alt:", type="tertiary",
            help="Setzt nur diesen Modus auf seine Startwerte zurück.",
            on_click=reset_calculation, args=(mode,),
        )


def sync_b_profile_from_vehicle():
    """Synchronisiert ORS-Profil aus Fahrzeugtyp in Modus B."""
    vehicle_type = st.session_state.get("b_vehicle_type")
    mapped_profile = VEHICLE_TO_ORS_PROFILE.get(vehicle_type, "driving-car")
    st.session_state["b_ors_profile"] = mapped_profile


def sync_b_vehicle_from_profile():
    """Synchronisiert Fahrzeugtyp aus ORS-Profil in Modus B."""
    profile = st.session_state.get("b_ors_profile")
    mapped_vehicle = ORS_PROFILE_TO_VEHICLE.get(profile, "Transporter / Sprinter")
    st.session_state["b_vehicle_type"] = mapped_vehicle


def sync_a_consumption_from_preset():
    """Synchronisiert Verbrauch aus Fahrzeug-Preset in Modus A."""
    preset = st.session_state.get("a_consumption_preset", "Standard/manuell")
    preset_value = A_CONSUMPTION_PRESETS.get(preset)
    if preset_value is not None:
        st.session_state["a_consumption_manual_override"] = False
        st.session_state["a_diesel_consumption"] = preset_value


def mark_a_consumption_manual_override():
    """Merkt sich, dass der Verbrauch manuell überschrieben wurde."""
    st.session_state["a_consumption_manual_override"] = True


def sync_a_vehicle_for_liftgate():
    """Hebebühnenfahrten laufen standardmäßig auf Koffersprinter."""
    if st.session_state.get("a_liftgate_required"):
        st.session_state["a_consumption_preset"] = "Koffersprinter"
        sync_a_consumption_from_preset()


def fetch_a_diesel_price_from_tankerkoenig():
    """Lädt einen Dieselpreis nahe dem Hauptstandort in Siegen."""
    fetched_at = datetime.now(APP_TIMEZONE)
    tankerkoenig_api = get_tankerkoenig_api_key()
    try:
        result = get_nearby_diesel_price(
            tankerkoenig_api.value,
            TANKERKOENIG_DEFAULT_LOCATION["lat"],
            TANKERKOENIG_DEFAULT_LOCATION["lng"],
            TANKERKOENIG_DEFAULT_RADIUS_KM,
        )
    except Exception as exc:
        st.session_state["a_fuel_fetch_error"] = str(exc)
        st.session_state.pop("a_fuel_fetch_result", None)
        return

    result["fetched_at"] = fetched_at.strftime("%d.%m.%Y %H:%M:%S")
    result["fetched_at_iso"] = fetched_at.isoformat()
    result["api_key_source"] = tankerkoenig_api.source
    st.session_state["a_diesel_current"] = round(result["price"], 3)
    st.session_state["a_fuel_fetch_result"] = result
    st.session_state.pop("a_fuel_fetch_error", None)


def ensure_a_diesel_price_loaded(max_age_minutes=15):
    """Lädt den Dieselpreis automatisch, wenn noch keiner vorliegt oder er veraltet ist."""
    result = st.session_state.get("a_fuel_fetch_result")
    if not result:
        fetch_a_diesel_price_from_tankerkoenig()
        return

    fetched_at_iso = result.get("fetched_at_iso")
    if not fetched_at_iso:
        fetch_a_diesel_price_from_tankerkoenig()
        return

    try:
        fetched_at = datetime.fromisoformat(fetched_at_iso)
    except ValueError:
        fetch_a_diesel_price_from_tankerkoenig()
        return

    age_minutes = (datetime.now(APP_TIMEZONE) - fetched_at).total_seconds() / 60
    if age_minutes >= max_age_minutes:
        fetch_a_diesel_price_from_tankerkoenig()


def round_down_to_price_ending_9(value):
    """Rundet auf den naechstniedrigeren Preis mit Endziffer 9 ab."""
    integer_value = int(float(value))
    if integer_value % 10 == 9:
        return integer_value
    return max(0, integer_value - (integer_value % 10) - 1)


def determine_case_d_base_markup(weight_class, length_class):
    """Ermittelt die stufenbasierte EK+-Aufschlagsbasis für Modus D."""
    if weight_class == "über 200 kg" or length_class == "ab 250 cm":
        return 150.0, "Schwer / lang"
    if weight_class == "100 bis 200 kg" and length_class == "unter 250 cm":
        return 110.0, "Mittel"
    return 80.0, "Leicht / kompakt"


def get_case_d_ek_notice(ek_net):
    """Gibt den operativen EK-Hinweis für Modus D zurück."""
    ek_value = float(ek_net)
    if ek_value == 0.0:
        return "missing_ek"
    if ek_value > 500.0:
        return "high_ek"
    return None


def calculate_case_d_ek_plus(ek_net, product_type, weight_class, length_class, adjustment_label):
    """Berechnet den pragmatischen EK+-Richtwert für Modus D."""
    product_surcharges = {
        "Stückgut Inland": 0.0,
        "Stückgut Ausland": 10.0,
        "Int. Express": 20.0,
    }
    adjustment_factors = {
        "-30 %": 0.70,
        "-20 %": 0.80,
        "-10 %": 0.90,
        "Standard": 1.00,
        "+10 %": 1.10,
        "+20 %": 1.20,
        "+30 %": 1.30,
    }
    base_markup, rule_tier = determine_case_d_base_markup(weight_class, length_class)
    product_surcharge = product_surcharges[product_type]
    standard_markup = base_markup + product_surcharge
    adjustment_factor = adjustment_factors[adjustment_label]
    adjusted_markup = standard_markup * adjustment_factor
    unrounded_vk = float(ek_net) + adjusted_markup
    rounded_vk = round_down_to_price_ending_9(unrounded_vk)

    return {
        "ek_net": float(ek_net),
        "product_type": product_type,
        "weight_class": weight_class,
        "length_class": length_class,
        "rule_tier": rule_tier,
        "base_markup": base_markup,
        "product_surcharge": product_surcharge,
        "standard_markup": standard_markup,
        "adjustment_label": adjustment_label,
        "adjustment_factor": adjustment_factor,
        "adjusted_markup": adjusted_markup,
        "unrounded_vk": unrounded_vk,
        "rounded_vk": rounded_vk,
    }


def fetch_case_a_ors_totals(start_address, target_address, api_key, profile, include_approach):
    """Berechnet optional die Anfahrt vom Hauptstandort plus die eigentliche Strecke."""
    route_segments = []

    if include_approach:
        approach_km, approach_minutes = get_ors_distance_and_duration_robust(
            A_MAIN_SITE_ADDRESS,
            start_address,
            api_key,
            profile,
        )
        route_segments.append(
            {
                "label": build_route_segment_label(
                    "Hauptstandort",
                    A_MAIN_SITE_ADDRESS,
                    "Start",
                    start_address,
                ),
                "distance_km": approach_km,
                "duration_minutes": approach_minutes,
            }
        )

    trip_km, trip_minutes = get_ors_distance_and_duration_robust(
        start_address,
        target_address,
        api_key,
        profile,
    )
    route_segments.append(
        {
            "label": build_route_segment_label(
                "Start",
                start_address,
                "Ziel",
                target_address,
            ),
            "distance_km": trip_km,
            "duration_minutes": trip_minutes,
        }
    )

    total_distance_km = sum(segment["distance_km"] for segment in route_segments)
    total_duration_minutes = sum(segment["duration_minutes"] for segment in route_segments)
    return total_distance_km, total_duration_minutes, route_segments




def address_input_with_autofill(label, query_key, api_key):
    """Render one shared A/B input and preserve the selected coordinate candidate."""
    pending_key = f"{query_key}__pending"
    candidate_key = f"{query_key}__candidate"
    if pending_key in st.session_state:
        pending_candidate = LocationCandidate.from_dict(st.session_state[pending_key])
        if pending_candidate is not None:
            st.session_state[query_key] = pending_candidate.display_label
            st.session_state[candidate_key] = pending_candidate.to_dict()
        del st.session_state[pending_key]

    query = st.text_input(
        label, key=query_key, placeholder="PLZ, Ort oder vollständige Adresse", autocomplete="off",
    )
    selected = query.strip()
    selected_candidate = LocationCandidate.from_dict(st.session_state.get(candidate_key))
    if selected_candidate and selected != selected_candidate.display_label:
        st.session_state.pop(candidate_key, None)
        selected_candidate = None

    lookup_error = ""
    if len(selected) >= 3 and not selected_candidate:
        try:
            local = selected_place(selected)
            if local:
                return replace(local, display_label=selected, query=selected)
            if is_local_search(selected):
                st.caption("Für die genaue PLZ den passenden Ort aus der Liste wählen.")
                return None if selected.isdigit() else LocationCandidate.manual(selected)
            suggestions = get_location_candidates(selected, api_key)
        except LocationResolutionError as exc:
            suggestions = []
            lookup_error = str(exc)
        except Exception:
            suggestions = []

        if suggestions:
            st.caption(f"Vorschläge für {label}:")
            shown = suggestions[:4]
            for i, suggestion in enumerate(shown):
                if st.button(
                    suggestion.display_label,
                    key=f"{query_key}_sugg_{i}",
                    width="stretch",
                ):
                    st.session_state[pending_key] = suggestion.to_dict()
                    st.rerun()
    if lookup_error:
        st.info(lookup_error)
    if selected_candidate and selected_candidate.warning:
        st.warning(selected_candidate.warning)

    return selected_candidate or LocationCandidate.manual(selected)


def render_ors_actions(mode, start, target, api_key, profile, *, include_approach=False):
    """Gemeinsame Routenabfrage für Selbstfahrt und externe Vergabe."""
    feedback_key = f"{mode}_ors_feedback"
    route = (start, target, profile, include_approach)
    approach = A_MAIN_SITE_ADDRESS if include_approach else None
    previous = st.session_state.get(feedback_key)
    if previous and previous.get("route") != route:
        st.session_state.pop(feedback_key)
    if not api_key:
        st.info(
            "Für die automatische Berechnung fehlt ORS_API_KEY in den Streamlit-Secrets. "
            "Kilometer lassen sich weiterhin manuell eintragen."
        )

    with st.container(horizontal=True, vertical_alignment="center"):
        fetch = st.button(
            "Route berechnen", icon=":material/route:", key=f"{mode}_fetch_ors",
            type="primary", disabled=not api_key, help="Distanz und Fahrzeit über ORS abrufen",
        )
        maps_url = build_google_maps_directions_url(start, target, approach_from=approach)
        if maps_url:
            st.link_button("Google Maps ↗", maps_url)

    if fetch:
        if not start or not target:
            st.warning("Bitte Startadresse und Zieladresse ausfüllen.")
            return
        with st.spinner("Route wird berechnet …"):
            try:
                if mode == "a":
                    km, minutes, segments = fetch_case_a_ors_totals(
                        start, target, api_key, profile, include_approach,
                    )
                else:
                    km, minutes = get_ors_distance_and_duration_robust(start, target, api_key, profile)
                    segments = []
                km, minutes = round(km, 1), round(minutes)
            except Exception as exc:
                feedback = build_ors_failure_feedback(exc, start, target, approach_from=approach)
            else:
                st.session_state[f"{mode}_km"] = km
                if mode == "a":
                    st.session_state["a_minutes"] = minutes
                feedback = {"state": "success", "km": km, "minutes": minutes, "segments": segments}
        st.session_state[feedback_key] = {**feedback, "route": route}

    feedback = st.session_state.get(feedback_key)
    if not feedback:
        return
    if feedback["state"] == "error":
        st.warning(f"{feedback['message']} Die eingetragenen Werte bleiben unverändert.")
        if feedback.get("details"):
            with st.expander("Technische Details"):
                st.code(feedback["details"], language="text", wrap_lines=True)
        return
    if st.session_state[f"{mode}_km"] != feedback["km"] or (
        mode == "a" and st.session_state["a_minutes"] != feedback["minutes"]
    ):
        st.session_state.pop(feedback_key)
        return
    distance = f"{feedback['km']:.1f}".replace(".", ",")
    st.success(f"ORS · {distance} km · {format_duration_compact(feedback['minutes'])}")
    for segment in feedback["segments"]:
        length = f"{segment['distance_km']:.1f}".replace(".", ",")
        st.caption(f"{segment['label']} · {length} km · {format_duration_compact(segment['duration_minutes'])}")


def append_c_piece_with_previous_values(session_state, previous_piece):
    """Append a Mode C piece and seed it with the previous piece's values."""
    next_id = int(session_state.get("c_piece_next_id", 1))
    initial_values = dict(session_state.get("c_piece_initial_values", {}))
    initial_values[next_id] = {
        "weight_kg": float(previous_piece["weight_kg"]),
        "length_cm": float(previous_piece["length_cm"]),
        "width_cm": float(previous_piece["width_cm"]),
        "height_cm": float(previous_piece["height_cm"]),
    }
    session_state["c_piece_initial_values"] = initial_values
    session_state["c_piece_ids"] = [*session_state.get("c_piece_ids", []), next_id]
    session_state["c_piece_next_id"] = next_id + 1
    session_state["c_expanded_piece_id"] = next_id
    return next_id


def get_case_c_exp_deku_reasons(cfg, pieces, is_pallet):
    """Return operational reasons that require EXP approval by the delivery DeKu station."""
    reasons = []
    if is_pallet:
        reasons.append("palettierte Sendung")
    metrics = [get_piece_metrics(cfg, piece) for piece in pieces]
    if any(item["longest_side_cm"] > 270.0 for item in metrics):
        reasons.append("Länge über 270 cm")
    if any(item["billable_weight"] > 50.0 for item in metrics):
        reasons.append("Abrechnungsgewicht über 50 kg")
    return reasons


def build_case_c_piece_rows(cfg, pieces):
    """Build detail rows and a final totals row for the Mode C package table."""
    rows = []
    metrics_list = [get_piece_metrics(cfg, piece) for piece in pieces]
    for idx, metrics in enumerate(metrics_list, start=1):
        rows.append(
            {
                "Packstück": str(idx),
                "Real kg": f"{metrics['real_weight']:.1f}",
                "Volumen kg": f"{metrics['volume_weight']:.1f}",
                "Abrechnung kg": f"{metrics['billable_weight']:.1f}",
                "Gurtmaß cm": f"{metrics['girth_plus_length']:.1f}",
            }
        )
    rows.append(
        {
            "Packstück": "Gesamt",
            "Real kg": f"{sum(row['real_weight'] for row in metrics_list):.1f}",
            "Volumen kg": f"{sum(row['volume_weight'] for row in metrics_list):.1f}",
            "Abrechnung kg": f"{sum(row['billable_weight'] for row in metrics_list):.1f}",
            "Gurtmaß cm": f"{sum(row['girth_plus_length'] for row in metrics_list):.1f}",
        }
    )
    return rows


def show_case_c():
    render_calculation_header("c", "C - Paketversand Deutschland")
    st.caption("Für pakettaugliche Sendungen innerhalb Deutschlands.")

    try:
        cfg = load_parcel_config()
    except Exception as exc:
        st.error(f"Tarifkonfiguration konnte nicht geladen werden: {exc}")
        return

    if "c_piece_ids" not in st.session_state:
        st.session_state["c_piece_ids"] = [0]
    if "c_piece_next_id" not in st.session_state:
        st.session_state["c_piece_next_id"] = 1
    if "c_form_version" not in st.session_state:
        st.session_state["c_form_version"] = 0

    # Box 1: Sendungsdaten
    with st.container(border=True):
        st.markdown("### 1. Sendungsdaten")
        c1, c2, c3, c4 = st.columns([1, 1, 1, 1.2])
        with c1:
            st.selectbox(
                "Zielland",
                ["DE - Deutschland"],
                index=0,
                disabled=True,
                key="c_country_ui",
            )
            country_code = "DE"
        with c2:
            st.session_state.setdefault("c_pickup_postal_code", "57072")
            pickup_postal_code = postcode_value(st.text_input(
                "Abhol-PLZ", key="c_pickup_postal_code", placeholder="PLZ oder Ort", autocomplete="off",
            ))
        with c3:
            st.metric("Anzahl Packstücke", len(st.session_state["c_piece_ids"]))
        with c4:
            shipment_count = st.number_input(
                "Sendungen je Abholung", min_value=1, step=1, key="c_shipment_count",
                help="Diese Sendung mitzählen. Mehrere Packstücke können zu einer Sendung gehören. "
                     "Der Rechner kalkuliert die Fracht nur für die hier erfasste Sendung.",
            )

    declared_goods_value = 0.0
    insurance_enabled = False

    pickup_area = determine_pickup_area(cfg, pickup_postal_code)
    if pickup_area is None:
        st.warning("Bitte den Abholort aus der Liste wählen oder die fünfstellige PLZ eingeben.")
        return
    st.caption(f"Abholgebiet laut PLZ: {pickup_area}")
    if pickup_area == "B":
        limits = cfg["pickup_area_rules"]["B"]["waiver_threshold_shipments"]
        st.caption(
            f"Der Gebietszuschlag entfällt bei EXP ab {limits['EXP']} und bei LZ48 "
            f"ab {limits['LZ48']} Sendungen je Abholung."
        )
    if pickup_area == "C":
        note = cfg.get("pickup_area_rules", {}).get("C", {}).get("note")
        if note:
            st.warning(f"Gebiet C: {note}")

    # Box 2: Packstück-Daten
    with st.container(border=True):
        st.markdown("### 2. Packstück-Daten")
        pieces = []
        piece_ids = list(st.session_state["c_piece_ids"])
        form_version = int(st.session_state.get("c_form_version", 0))
        expanded_piece_id = st.session_state.pop("c_expanded_piece_id", None)
        for idx, piece_id in enumerate(piece_ids, start=1):
            piece_initial_values = st.session_state.get("c_piece_initial_values", {}).get(
                piece_id, {}
            )
            with st.expander(
                f"Packstück {idx}",
                expanded=(piece_id == expanded_piece_id or (idx == 1 and len(piece_ids) == 1)),
            ):
                p1, p2, p3, p4, p5 = st.columns([1, 1, 1, 1, 0.8])
                with p1:
                    p_weight = st.number_input(
                        "Gewicht (kg)",
                        min_value=0.1,
                        value=float(piece_initial_values.get("weight_kg", 5.0)),
                        step=0.1,
                        key=f"c_v{form_version}_piece_{piece_id}_weight",
                    )
                with p2:
                    p_length = st.number_input(
                        "Länge (cm)",
                        min_value=1.0,
                        value=float(piece_initial_values.get("length_cm", 40.0)),
                        step=1.0,
                        key=f"c_v{form_version}_piece_{piece_id}_length",
                    )
                with p3:
                    p_width = st.number_input(
                        "Breite (cm)",
                        min_value=1.0,
                        value=float(piece_initial_values.get("width_cm", 30.0)),
                        step=1.0,
                        key=f"c_v{form_version}_piece_{piece_id}_width",
                    )
                with p4:
                    p_height = st.number_input(
                        "Höhe (cm)",
                        min_value=1.0,
                        value=float(piece_initial_values.get("height_cm", 20.0)),
                        step=1.0,
                        key=f"c_v{form_version}_piece_{piece_id}_height",
                    )
                with p5:
                    st.caption("")
                    if idx > 1 and st.button("🗑️ Löschen", key=f"c_delete_piece_{piece_id}", width="stretch"):
                        st.session_state["c_piece_ids"] = [pid for pid in st.session_state["c_piece_ids"] if pid != piece_id]
                        st.rerun()
                pieces.append(
                    {
                        "weight_kg": float(p_weight),
                        "length_cm": float(p_length),
                        "width_cm": float(p_width),
                        "height_cm": float(p_height),
                    }
                )

                if idx == len(piece_ids):
                    if st.button("➕ Packstück hinzufügen", key=f"c_add_piece_after_{piece_id}"):
                        append_c_piece_with_previous_values(st.session_state, pieces[-1])
                        st.rerun()

        st.caption("IATA-Formel: L x B x H (cm) / 5000 = Volumengewicht (kg)")
        st.caption("Als Länge zählt immer die längste Seite. Gurtmaß = Länge + 2 × (Breite + Höhe)")

        piece_rows = build_case_c_piece_rows(cfg, pieces)
        st.dataframe(piece_rows, width="stretch", hide_index=True)

    selected_services = []
    selected_exp_services = []
    island_service_selected = False
    lz48_blocked_by_exp_timing = False
    is_pallet = False
    is_non_parcel = False
    is_late_registration = False
    is_late_pickup = False
    self_dropoff_after_19 = False
    pickup_window_options = [
        row["label"] for row in cfg.get("late_pickup_rules", {}).get("time_window_fees", [])
    ]
    st.session_state.setdefault("c_pickup_window", pickup_window_options[0] if pickup_window_options else None)
    pickup_timing = "standard"

    with st.expander("Erweitert (Extras & Co)", expanded=False):
        declared_goods_value = st.number_input(
            "Warenwert (EUR)",
            min_value=0.0,
            step=10.0,
            key="c_goods_value",
        )
        insurance_enabled = st.checkbox(
            "Höherversicherung aktivieren",
            value=False,
            key="c_insurance_enabled",
            help="Nur bei aktivem Haken und Warenwert über 250 EUR wird ein Zuschlag berechnet.",
        )
        st.caption("Zusatzservices, Spätabholung und Spezialoptionen")

        service_keys = list(cfg["extra_delivery_services"].keys())
        if "c_services" in st.session_state:
            st.session_state["c_services"] = [
                key for key in st.session_state["c_services"] if key in service_keys
            ]

        exp_services_cfg = (
            cfg.get("carrier_specific_surcharges", {})
            .get("EXP", {})
            .get("extra_services", {})
        )
        exp_service_keys = list(exp_services_cfg.keys())
        if "c_exp_services" in st.session_state:
            st.session_state["c_exp_services"] = [
                key for key in st.session_state["c_exp_services"] if key in exp_service_keys
            ]
        time_service_keys = [k for k in exp_service_keys if k.startswith("time_")]
        day_service_keys = [k for k in ["saturday_exp", "sunday_holiday"] if k in exp_service_keys]
        if "c_exp_time_service" not in st.session_state:
            st.session_state["c_exp_time_service"] = ""
        if st.session_state["c_exp_time_service"] not in ([""] + time_service_keys):
            st.session_state["c_exp_time_service"] = ""
        if "c_exp_day_service" not in st.session_state:
            st.session_state["c_exp_day_service"] = ""
        if st.session_state["c_exp_day_service"] not in ([""] + day_service_keys):
            st.session_state["c_exp_day_service"] = ""

        s1, s2, s3 = st.columns(3)
        with s1:
            selected_services = st.multiselect(
                "Optionale Zusatzleistungen",
                service_keys,
                format_func=lambda k: cfg["extra_delivery_services"][k]["label"],
                key="c_services",
                placeholder="Extras auswählen",
            )
        with s2:
            st.caption("Spätanmeldung wird über die Checkbox unten gesteuert.")
        with s3:
            is_pallet = st.checkbox("Palettensendung", value=False, key="c_is_pallet")
            is_non_parcel = st.checkbox("Nicht pakettauglich", value=False, key="c_non_parcel")

        exp_time_choice = st.selectbox(
            "EXP Terminzustellung (exklusiv)",
            [""] + time_service_keys,
            index=([""] + time_service_keys).index(st.session_state["c_exp_time_service"]),
            format_func=lambda k: "Kein Terminservice" if k == "" else exp_services_cfg[k]["label"],
            key="c_exp_time_service",
        )
        exp_day_choice = st.selectbox(
            "EXP Zustelltag",
            [""] + day_service_keys,
            index=([""] + day_service_keys).index(st.session_state["c_exp_day_service"]),
            format_func=lambda k: "Werktag (Standard)" if k == "" else exp_services_cfg[k]["label"],
            key="c_exp_day_service",
        )
        selected_exp_non_time_services = st.multiselect(
            "EXP Zusatzservices (ohne Termin-/Tagesservice)",
            [k for k in exp_service_keys if k not in time_service_keys and k not in day_service_keys],
            format_func=lambda k: exp_services_cfg[k]["label"],
            key="c_exp_services",
            placeholder="Extras auswählen",
        )
        selected_exp_services = list(selected_exp_non_time_services)
        if exp_time_choice:
            selected_exp_services.append(exp_time_choice)
        if exp_day_choice:
            selected_exp_services.append(exp_day_choice)
        island_service_selected = "inselzustellung" in selected_exp_services

        # Wenn EXP-Terminservices gewählt sind, ist LZ48 automatisch ausgeschlossen.
        exp_time_commitment_keys = {"time_08", "time_09", "time_10", "time_12", "fixtermin"}
        lz48_blocked_by_exp_timing = any(
            service_key in exp_time_commitment_keys for service_key in selected_exp_services
        )

        st.markdown("**Spätabholung (EXP & LZ48)**")
        lp1, lp2, lp3, lp4 = st.columns(4)
        with lp1:
            is_late_registration = st.checkbox(
                "Spätanmeldung",
                value=False,
                key="c_late_registration",
                help="Cutoff: nach 17 Uhr in Gebiet A, nach 16 Uhr in Gebiet B.",
            )
        with lp2:
            is_late_pickup = st.checkbox(
                "Spätabholung erforderlich",
                value=False,
                key="c_late_pickup_required",
            )
        with lp3:
            st.text_input(
                "Gebiet (aus PLZ)",
                value=pickup_area,
                disabled=True,
            )
        with lp4:
            pickup_window = st.selectbox(
                "Abholfenster",
                pickup_window_options,
                index=0,
                key="c_pickup_window",
                disabled=not is_late_pickup,
            )

        st.info("Cutoff: nach 17 Uhr in Gebiet A, nach 16 Uhr in Gebiet B.")
        if is_late_pickup:
            extra_rate = cfg["late_pickup_rules"]["additional_shipment_fee_eur"]
            st.caption(f"Je weitere Sendung {format_eur(extra_rate)} · "
                       f"insgesamt zusätzlich {format_eur((shipment_count - 1) * extra_rate)}")
        self_dropoff_after_19 = st.checkbox(
            "Selbstanlieferung ab 19 Uhr (nur Gebiet A)",
            value=False,
            key="c_self_dropoff_after_19",
            disabled=(not is_late_pickup) or pickup_area != "A",
        )
        pickup_timing = "late_registration" if is_late_registration else "standard"

    blocking, warnings = evaluate_shipment_eligibility(
        cfg, country_code, pieces, is_pallet, is_non_parcel
    )
    if warnings:
        for msg in warnings:
            st.warning(msg)
    if blocking:
        st.error("Sendung nicht für Modus C geeignet:")
        for msg in blocking:
            st.write(f"- {msg}")
        st.info("Empfehlung: bitte Modus A/B oder Speditionsprozess nutzen.")
        return

    exp_reasons = evaluate_carrier_eligibility(
        cfg, "EXP", pieces, selected_exp_services
    )
    lz48_reasons = evaluate_carrier_eligibility(cfg, "LZ48", pieces, [])
    if is_pallet:
        lz48_reasons.append("Palettensendung ist für LZ48 nicht möglich.")
    if lz48_blocked_by_exp_timing:
        lz48_reasons.append(
            "Ausgewählter EXP-Terminservice (z. B. 8/9/10/12 Uhr oder Fixtermin) macht LZ48 unzulässig."
        )

    deku_reasons = get_case_c_exp_deku_reasons(cfg, pieces, is_pallet)
    needs_deku_check = bool(deku_reasons)
    if needs_deku_check:
        st.warning(
            "Wichtiger EXP-Hinweis für Dispo: Vor Beauftragung bitte zwingend mit der "
            "ausliefernden DeKu-Station klären, "
            f"ob die Zustellung möglich ist ({', '.join(deku_reasons)})."
        )
    if island_service_selected:
        st.warning(
            "Inselzustellung ist möglicherweise realisierbar, aber nur nach expliziter Prüfung mit der DeKu-Station "
            "(Preis auf Anfrage / manuelle Freigabe)."
        )
    render_case_c_plausibility_checks(
        exp_reasons,
        lz48_reasons,
        needs_deku_check,
        island_service_selected,
        is_late_registration,
        is_late_pickup,
        insurance_enabled,
        declared_goods_value,
    )

    pickup_context = {
        "is_late_registration": is_late_registration,
        "is_late_pickup": is_late_pickup,
        "pickup_area": pickup_area,
        "pickup_window": pickup_window,
        "shipment_count": shipment_count,
        "self_dropoff_after_19": self_dropoff_after_19,
    }
    exp = None if exp_reasons else calculate_case_c_tariff(
        cfg, "EXP", pieces, selected_services, pickup_timing, declared_goods_value,
        selected_exp_services, pickup_context, insurance_enabled=insurance_enabled,
    )
    lz48 = None if lz48_reasons else calculate_case_c_tariff(
        cfg, "LZ48", pieces, selected_services, pickup_timing, declared_goods_value,
        [], pickup_context, insurance_enabled=insurance_enabled,
    )

    with st.container(border=True):
        st.markdown("### 3. Tarifvergleich (Ergebnis)")
        lz48_not_offerable_vs_exp = (
            exp is not None and lz48 is not None and lz48["total"] >= exp["total"]
        )
        diff_pct = None
        if exp is not None and lz48 is not None:
            price_diff = abs(exp["total"] - lz48["total"])
            price_ref = min(exp["total"], lz48["total"]) if min(exp["total"], lz48["total"]) > 0 else 1.0
            diff_pct = (price_diff / price_ref) * 100
        t1, t2 = st.columns(2)
        for col, carrier_code, result, reasons in [
            (t1, "EXP", exp, exp_reasons),
            (t2, "LZ48", lz48, lz48_reasons),
        ]:
            with col:
                carrier_label = cfg["tariffs"][carrier_code]["carrier_label"]
                service_label = cfg["tariffs"][carrier_code].get("service_label", carrier_code)

                if reasons:
                    render_case_c_carrier_header(
                        carrier_label,
                        service_label,
                        carrier_code,
                        "Nicht möglich",
                        muted=True,
                    )
                    st.error("Nicht möglich für diese Sendung.")
                    for reason in reasons:
                        st.write(f"- {reason}")
                elif result is None:
                    render_case_c_carrier_header(
                        carrier_label,
                        service_label,
                        carrier_code,
                        "Nicht möglich",
                        muted=True,
                    )
                    st.error("Kein gültiges Gewichtsband für diese Sendung.")
                else:
                    alternative_result = None
                    if carrier_code == "EXP":
                        if (
                            lz48 is not None
                            and exp is not None
                            and lz48["total"] < exp["total"]
                        ):
                            alternative_result = lz48
                    elif carrier_code == "LZ48":
                        if (
                            exp is not None
                            and lz48 is not None
                            and exp["total"] < lz48["total"]
                        ):
                            alternative_result = exp
                    muted_product = False
                    if carrier_code == "LZ48" and exp is not None and lz48 is not None:
                        muted_product = lz48_not_offerable_vs_exp or (diff_pct is not None and diff_pct < 25)
                    elif carrier_code == "EXP" and exp is not None and lz48 is None:
                        muted_product = False

                    status_label = "Möglich"
                    if carrier_code == "LZ48" and lz48_not_offerable_vs_exp:
                        status_label = "Möglich, aber nicht empfohlen"
                    elif carrier_code == "LZ48" and diff_pct is not None and diff_pct < 25 and exp is not None:
                        status_label = "Möglich als Alternative"

                    render_case_c_carrier_header(
                        carrier_label,
                        service_label,
                        carrier_code,
                        status_label,
                        muted=muted_product,
                    )

                    if carrier_code == "LZ48" and lz48_not_offerable_vs_exp:
                        st.markdown(
                            '<div class="vw-casec-note">In diesem Fall bitte EXP priorisieren. '
                            "LZ48 ist nicht günstiger als das schnellere Produkt.</div>",
                            unsafe_allow_html=True,
                        )
                    offer_text = build_case_c_offer_text(result, alternative_result)
                    render_recommendation_card(
                        "Empfohlener Angebotspreis",
                        result["total"],
                        result["carrier_label"],
                        f"{result.get('service_label', carrier_code)} ({carrier_code})",
                        f"c_reco_{carrier_code.lower()}",
                        copy_text=offer_text,
                        subline="Direkt als Angebot für diesen Tarif verwendbar",
                        action_hint="Preis oder Angebotstext direkt kopierbar",
                        muted=muted_product,
                    )
                    with st.expander("Aufschlüsselung (Preisbausteine)", expanded=False):
                        rows = build_case_c_price_rows(result)
                        st.table([{"Baustein": name, "Betrag": format_eur(amount)} for name, amount in rows])
                        render_copy_text_button(
                            "Preisbausteine kopieren",
                            build_case_c_price_bullets(result),
                            f"c_price_blocks_{carrier_code.lower()}",
                        )

        render_case_c_recommendation(exp, lz48)


def show_case_a():
    render_calculation_header("a", "A - Selbst fahren")

    try:
        pricing_config = load_pricing_config()
    except PricingConfigError as exc:
        st.error(f"Preiskonfiguration für Modus A ist nicht verfügbar: {exc}")
        st.stop()

    if "a_km" not in st.session_state:
        st.session_state["a_km"] = 92.0
    if "a_minutes" not in st.session_state:
        st.session_state["a_minutes"] = 72
    st.session_state["a_diesel_base"] = 1.700
    if "a_diesel_current" not in st.session_state:
        st.session_state["a_diesel_current"] = 0.0
    if "a_diesel_consumption" not in st.session_state:
        st.session_state["a_diesel_consumption"] = 10.0
    if "a_consumption_preset" not in st.session_state:
        st.session_state["a_consumption_preset"] = "Standard/manuell"
    if "a_consumption_manual_override" not in st.session_state:
        st.session_state["a_consumption_manual_override"] = False
    if "a_include_hq_approach" not in st.session_state:
        st.session_state["a_include_hq_approach"] = True
    if "a_liftgate_required" not in st.session_state:
        st.session_state["a_liftgate_required"] = False

    if (
        st.session_state["a_consumption_preset"] == "Standard/manuell"
        and not st.session_state["a_consumption_manual_override"]
    ):
        st.session_state["a_diesel_consumption"] = 10.0

    st.markdown("### 1. Eingabe")
    input_col, options_col = st.columns([1.15, 1], gap="medium")
    with input_col:
        with st.container(border=True):
            st.markdown("**Strecke und Fahrzeit**")
            with st.expander("Route ermitteln (ORS)", expanded=True):
                ors_api = get_ors_api_key()
                api_key = ors_api.value
                start_address = address_input_with_autofill("Startadresse", "a_start_address", api_key)
                target_address = address_input_with_autofill("Zieladresse", "a_target_address", api_key)
                include_approach = st.toggle(
                    "Anfahrt ab Siegen City einrechnen",
                    key="a_include_hq_approach",
                    help="Berücksichtigt die Anfahrt von Heeserstraße 5, 57072 Siegen zur Startadresse.",
                )
                render_ors_actions(
                    "a", start_address, target_address, api_key, "driving-car",
                    include_approach=include_approach,
                )

            col1, col2 = st.columns(2, gap="medium")
            with col1:
                km = st.number_input("Einfache Strecke (km)", min_value=0.0, step=1.0, key="a_km")
            with col2:
                one_way_minutes = st.number_input(
                    "Einfache Fahrzeit (min)", min_value=0, step=1, key="a_minutes"
                )
            if one_way_minutes > 240:
                st.warning(
                    "Achtung! Bitte Lenkzeiten von max. 4,5h bei Tourplanung berücksichtigen."
                )

    with options_col:
        with st.container(border=True):
            st.markdown("**Fahrzeug und Zuschläge**")
            option_col1, option_col2 = st.columns([1.05, 0.95], vertical_alignment="center")
            with option_col1:
                st.selectbox(
                    "Fahrzeug",
                    list(A_CONSUMPTION_PRESETS.keys()),
                    key="a_consumption_preset",
                    on_change=sync_a_consumption_from_preset,
                )
            with option_col2:
                liftgate_icon_path = Path(__file__).with_name("assets").joinpath("liftgate_icon.svg")
                render_icon_toggle(
                    "Hebebühne",
                    "a_liftgate_required",
                    "A.1 verwendet die zentral gepflegten Hebebühnenpreise. A.2: +20 %. Nur, falls kundenseitig erwünscht/erforderlich.",
                    icon_path=str(liftgate_icon_path) if liftgate_icon_path.exists() else None,
                    on_change=sync_a_vehicle_for_liftgate,
                )

            st.session_state.setdefault("a_use_fuel_adjustment", True)
            use_fuel_adjustment = st.checkbox(
                "Spritpreisanpassung anwenden",
                key="a_use_fuel_adjustment",
                help="Berechnet einen Aufschlag pro km aus Dieselpreis-Differenz und Verbrauch.",
            )
            a1_extra_per_km = 0.0
            diesel_diff = 0.0
            consumption_l_per_100km = 0.0
            if use_fuel_adjustment:
                ensure_a_diesel_price_loaded()
                fuel_fetch_error = st.session_state.get("a_fuel_fetch_error")
                fuel_fetch_result = st.session_state.get("a_fuel_fetch_result")
                fuel_button_label = (
                    "Tagespreis aktualisieren" if fuel_fetch_result and not fuel_fetch_error else "Tagespreis laden"
                )

                f1, f2, f3 = st.columns([1, 1.1, 1])
                with f1:
                    diesel_base = st.number_input(
                        "Dieselbasis (€/l)",
                        min_value=0.0,
                        step=0.001,
                        format="%.3f",
                        key="a_diesel_base",
                        disabled=True,
                    )
                with f2:
                    diesel_current = st.session_state["a_diesel_current"]
                    if fuel_fetch_result and not fuel_fetch_error:
                        st.metric("Diesel aktuell (€/l)", f"{diesel_current:.3f}".replace(".", ","))
                    else:
                        st.metric("Diesel aktuell (€/l)", "–")
                with f3:
                    consumption_l_per_100km = st.number_input(
                        "Verbrauch (L/100 km)",
                        min_value=0.0,
                        step=0.1,
                        key="a_diesel_consumption",
                        on_change=mark_a_consumption_manual_override,
                    )
                if st.button(
                    fuel_button_label,
                    key="a_fetch_tankerkoenig",
                    type="primary" if not fuel_fetch_result else "secondary",
                    icon=":material/refresh:",
                    help="Lädt den Durchschnitt der Dieselpreise nahe unserem Hauptstandort in Siegen.",
                ):
                    with st.spinner("Tagespreis wird geladen …"):
                        fetch_a_diesel_price_from_tankerkoenig()
                    st.rerun()
                if fuel_fetch_error:
                    st.error(f"Tankerkönig-Abruf fehlgeschlagen: {fuel_fetch_error}")
                elif fuel_fetch_result:
                    st.caption(
                        f"Durchschnitt aus {fuel_fetch_result['station_count']} Stationen "
                        f"im Umkreis von {fuel_fetch_result['radius_km']:.0f} km "
                        f"· {fuel_fetch_result['open_station_count']} geöffnet · {fuel_fetch_result['fetched_at']}"
                    )
                diesel_diff = max(0.0, diesel_current - diesel_base)
                a1_extra_per_km = diesel_diff * (consumption_l_per_100km / 100.0)
                surcharge = f"{a1_extra_per_km:.3f}".replace(".", ",")
                difference = f"{diesel_diff:.2f}".replace(".", ",")
                st.caption(f"Aufschlag A.1 · {surcharge} €/km (Differenz {difference} €/l)")
                with st.expander("Technische Hinweise", expanded=False):
                    st.caption(
                        f"Abrufbasis: {TANKERKOENIG_DEFAULT_LOCATION['label']} "
                        f"({TANKERKOENIG_DEFAULT_LOCATION['lat']:.4f}, {TANKERKOENIG_DEFAULT_LOCATION['lng']:.4f}), "
                        f"Radius {TANKERKOENIG_DEFAULT_RADIUS_KM:.0f} km."
                    )
                    st.caption("Der Dieselpreis wird automatisch geladen und etwa alle 15 Minuten aktualisiert.")
                    st.caption(f"ORS-Key-Quelle: {ors_api.source if api_key else 'nicht vorhanden'}")
                    if fuel_fetch_result:
                        st.caption(f"Tankerkönig-Key-Quelle: {fuel_fetch_result['api_key_source']}")
            else:
                diesel_base = st.session_state["a_diesel_base"]
                diesel_current = st.session_state["a_diesel_current"]
                consumption_l_per_100km = st.session_state["a_diesel_consumption"]

    (
        lower_price,
        price_mid,
        upper_price,
        total_minutes,
        price_a1,
        price_a2,
        price_a1_base,
        fuel_surcharge_total,
        a1_base_fee,
        a1_rate_per_km,
        a2_multiplier,
    ) = calculate_case_a(
        km,
        one_way_minutes,
        a1_extra_per_km,
        st.session_state["a_liftgate_required"],
        pricing_config,
    )
    rounded_lower_price = round_down_to_odd_price(lower_price)
    rounded_mid_price = round_down_to_odd_price(price_mid)
    rounded_upper_price = round_down_to_odd_price(upper_price)
    rounded_price_a1 = round_down_to_odd_price(price_a1)
    rounded_price_a2 = round_down_to_odd_price(price_a2)

    st.markdown("### 2. Ergebnis")
    lower_source = (
        "km-basiert (A.1 Formel)"
        if price_a1 <= price_a2
        else "zeitbasiert (A.2 Formel)"
    )
    upper_source = (
        "zeitbasiert (A.2 Formel)"
        if price_a1 <= price_a2
        else "km-basiert (A.1 Formel)"
    )
    mid_source = "gemischt (Mittelwert aus A.1 und A.2)"
    if "a_selected_option" not in st.session_state:
        st.session_state["a_selected_option"] = "Mittelwert"

    selected_option = st.session_state["a_selected_option"]
    selected_prices = {
        "Untergrenze": rounded_lower_price,
        "Mittelwert": rounded_mid_price,
        "Obergrenze": rounded_upper_price,
    }
    selected_sources = {
        "Untergrenze": lower_source,
        "Mittelwert": mid_source,
        "Obergrenze": upper_source,
    }
    selected_key = {
        "Untergrenze": "lower",
        "Mittelwert": "mid",
        "Obergrenze": "upper",
    }

    result_col, summary_col = st.columns([1.3, 1], gap="large")
    with result_col:
        with st.container(border=True):
            st.markdown("**VK-Vorschläge**")
            st.caption("Alle folgenden Werte sind VK-Vorschläge (Verkaufspreise) für den Kunden.")
            c1, c2, c3 = st.columns(3, gap="medium")
            with c1:
                st.metric("Untergrenze (VK)", format_eur(rounded_lower_price))
                st.caption(format_eur_per_km(rounded_lower_price, km))
                st.caption(lower_source)
            with c2:
                st.metric("Mittelwert (VK)", format_eur(rounded_mid_price))
                st.caption(format_eur_per_km(rounded_mid_price, km))
                st.caption(mid_source)
            with c3:
                st.metric("Obergrenze (VK)", format_eur(rounded_upper_price))
                st.caption(format_eur_per_km(rounded_upper_price, km))
                st.caption(upper_source)

            st.markdown("**Preis für Angebot auswählen**")
            current_a_option = st.session_state["a_selected_option"]
            s1, s2, s3 = st.columns(3)
            with s1:
                a_lower_active = current_a_option == "Untergrenze"
                if st.button(
                    "✓ Untergrenze" if a_lower_active else "Untergrenze",
                    key="a_pick_lower",
                    width="stretch",
                    type="primary" if a_lower_active else "secondary",
                ):
                    st.session_state["a_selected_option"] = "Untergrenze"
                    st.rerun()
                st.caption(lower_source)
            with s2:
                a_mid_active = current_a_option == "Mittelwert"
                if st.button(
                    "✓ Mittelwert" if a_mid_active else "Mittelwert",
                    key="a_pick_mid",
                    width="stretch",
                    type="primary" if a_mid_active else "secondary",
                ):
                    st.session_state["a_selected_option"] = "Mittelwert"
                    st.rerun()
                st.caption(mid_source)
            with s3:
                a_upper_active = current_a_option == "Obergrenze"
                if st.button(
                    "✓ Obergrenze" if a_upper_active else "Obergrenze",
                    key="a_pick_upper",
                    width="stretch",
                    type="primary" if a_upper_active else "secondary",
                ):
                    st.session_state["a_selected_option"] = "Obergrenze"
                    st.rerun()
                st.caption(upper_source)

    with summary_col:
        with st.container(border=True):
            render_recommendation_card(
                "Empfohlener Preis für das Angebot",
                selected_prices[selected_option],
                selected_option,
                selected_sources[selected_option],
                f"a_{selected_key[selected_option]}",
            )
        with st.container(border=True):
            render_confidence_box(
                rounded_lower_price,
                rounded_upper_price,
                "A-Modell (A.1 vs. A.2)",
            )

    with st.expander("Kurze Herleitung", expanded=False):
        a1_formula_label = "A.1 Formel"
        if use_fuel_adjustment:
            a1_formula_label += " (mit Spritaufschlag)"
        if st.session_state["a_liftgate_required"]:
            a1_formula_label += " + Hebebühnenzuschlag"

        a1_formula_text = (
            f"{a1_base_fee:,.2f} EUR + ({a1_rate_per_km:,.2f} EUR x {km:.1f} km)"
        ).replace(",", "X").replace(".", ",").replace("X", ".")
        if use_fuel_adjustment:
            st.write(
                f"{a1_formula_label}: "
                f"{a1_formula_text} + "
                f"({a1_extra_per_km:.3f} EUR/km x {km:.1f} km) = {format_eur(rounded_price_a1)}"
            )
            st.caption(
                f"Spritaufschlag gesamt: {format_eur(fuel_surcharge_total)} "
                f"(Differenz {diesel_diff:.2f} EUR/L, Verbrauch {consumption_l_per_100km:.1f} L/100 km)"
            )
        else:
            st.write(f"{a1_formula_label}: {a1_formula_text} = {format_eur(rounded_price_a1)}")
        a2_base_price = price_a2 / a2_multiplier if a2_multiplier else price_a2
        st.write(
            "A.2 Formel: "
            f"(2 x {one_way_minutes} min + 30 min) = {total_minutes:.0f} min, "
            f"das entspricht {total_minutes / 60:.2f} h x {format_eur(case_a_hourly_rate(pricing_config))}/h "
            f"= {format_eur(a2_base_price)}"
            + (
                f" x {a2_multiplier:.1f} = {format_eur(rounded_price_a2)}"
                if a2_multiplier != 1.0
                else f" -> final {format_eur(rounded_price_a2)}"
            )
        )
        st.write(
            f"Dynamische Sortierung: Untergrenze = {format_eur(rounded_lower_price)}, "
            f"Obergrenze = {format_eur(rounded_upper_price)}"
        )

def select_case_b_price(option):
    st.session_state["b_selected_option"] = option


def case_b_margin_label(ek_price, vk_price):
    margin = vk_price - ek_price
    percent = f"{100 * margin / vk_price:.1f}".replace(".", ",") if vk_price else "–"
    return f"{format_eur(margin)} ({percent} %)"


def render_case_b_price_button(option, caption, price, ek_price, km, key):
    """Gesperrte Werte bleiben als Vergleich sichtbar, ohne Angebotsaktion."""
    allowed = case_b_can_offer(ek_price, price)
    active = allowed and st.session_state["b_selected_option"] == option
    st.caption(caption)
    st.button(
        f"{'✓ ' if active else ''}{format_eur(price)} · {format_eur_per_km(price, km)}",
        key=key, width="stretch", type="primary" if active else "secondary",
        disabled=not allowed, on_click=select_case_b_price, args=(option,),
    )
    if allowed:
        st.caption(f"Marge {case_b_margin_label(ek_price, price)}")
    elif ek_price > 0:
        st.caption(f"Gesperrt · {format_eur(ek_price - price)} unter EK")


def show_case_b():
    render_calculation_header("b", "B - Extern vergeben")

    if "b_km" not in st.session_state:
        st.session_state["b_km"] = 150.0
    if "b_ors_profile" not in st.session_state:
        st.session_state["b_ors_profile"] = "driving-car"
    if "b_vehicle_type" not in st.session_state:
        st.session_state["b_vehicle_type"] = ORS_PROFILE_TO_VEHICLE.get(
            st.session_state["b_ors_profile"], "Transporter / Sprinter"
        )

    with st.container(border=True):
        st.markdown("### 1. Eingabe")
        with st.expander("Route ermitteln (ORS)", expanded=True):
            api_key = get_ors_api_key().value
            origin_col, target_col, profile_col = st.columns([1, 1, 0.7])
            with origin_col:
                start = address_input_with_autofill("Startadresse", "b_start_address", api_key)
            with target_col:
                target = address_input_with_autofill("Zieladresse", "b_target_address", api_key)
            with profile_col:
                profile = st.selectbox(
                    "Fahrprofil",
                    ["driving-car", "driving-hgv", "cycling-regular", "foot-walking"],
                    key="b_ors_profile",
                    format_func=lambda p: ORS_PROFILE_LABELS.get(p, p),
                    on_change=sync_b_vehicle_from_profile,
                )
            render_ors_actions("b", start, target, api_key, profile)

        col1, col2, col3 = st.columns([1, 1.4, 1])
        with col1:
            km = st.number_input("Kilometer", min_value=0.0, step=1.0, key="b_km")
        with col2:
            vehicle_type = st.selectbox(
                "Fahrzeugtyp",
                list(RATE_TABLE.keys()),
                key="b_vehicle_type",
                on_change=sync_b_profile_from_vehicle,
            )
        with col3:
            st.session_state.setdefault("b_ek_price", 200.0)
            ek_price = st.number_input(
                "Einkaufspreis (EK)", min_value=0.0, step=1.0, key="b_ek_price"
            )

    ek_prices = calculate_case_b_ek(ek_price)
    distance_class, rates, table_prices = calculate_case_b_table(km, vehicle_type)
    table_ek_min = table_prices["Tabellen-Min"]
    table_ek_mid = table_prices["Tabellen-Mittel"]
    table_ek_max = table_prices["Tabellen-Max"]

    with st.container(border=True):
        st.markdown("### 2. EK-Bewertung")
        ek_col1, ek_col2, ek_col3 = st.columns(3)
        ek_col1.metric("EK-Richtwert Min", format_eur(table_ek_min))
        ek_col2.metric("EK-Richtwert Mittel", format_eur(table_ek_mid))
        ek_col3.metric("EK-Richtwert Max", format_eur(table_ek_max))

        nearest_key = min(
            ("min", "mittel", "max"),
            key=lambda k: abs(
                ek_price
                - {
                    "min": table_ek_min,
                    "mittel": table_ek_mid,
                    "max": table_ek_max,
                }[k]
            ),
        )

        if ek_price <= 0:
            st.info("Bitte den tatsächlichen Einkaufspreis für die Angebotskalkulation eingeben.")
            return
        if ek_price <= table_ek_min or nearest_key == "min":
            st.success(
                "Sehr guter EK nahe am unteren Richtwert. Bitte Partner und Leistungsumfang prüfen. "
                "Bei besonders gutem Einkauf kommt auch ×1,5 infrage."
            )
        elif ek_price >= table_ek_max or nearest_key == "max":
            st.warning("EK am oberen Richtwert oder darüber. Wenn möglich weitere Partner prüfen.")
        else:
            st.info("Der EK liegt im Mittelfeld. Das übliche Ziel ist EK ×1,4.")

    st.session_state.setdefault("b_selected_option", "EK x 1,4")
    prices = dict(ek_prices)
    labels = {key: key.replace(" x ", " ×") for key in ek_prices}
    scenarios = [
        [("EK x 1,4", "Standardziel", "b_pick_ek_14"), ("EK x 1,3", "Harter Wettbewerb", "b_pick_ek_13")],
        [("EK x 1,2", "Ausnahme oder Neukunde", "b_pick_ek_12"), ("EK x 1,5", "Nur bei sehr gutem EK", "b_pick_ek_15")],
    ]

    with st.container(border=True):
        st.markdown("### 3. VK-Vorschläge")
        method_left, method_right = st.columns(2, gap="large")
        with method_left:
            render_method_card(
                "Tatsächlicher Einkaufspreis",
                "Der Faktor bezieht sich auf den EK. Die Marge zeigt den Anteil am gerundeten VK.",
            )
            for pair in scenarios:
                for column, (option, scenario, key) in zip(st.columns(2), pair):
                    with column:
                        render_case_b_price_button(
                            option, f"{labels[option]} · {scenario}", prices[option], ek_price, km, key,
                        )

        with method_right:
            render_method_card(
                "Vergleich mit EK-Richtwerten",
                "Die Tabellenpreise hängen von Fahrzeug und Strecke ab. Unter dem tatsächlichen EK sind sie gesperrt.",
                tone="secondary",
            )
            bands = [
                ("min", "Min", table_ek_min, 1.3),
                ("mid", "Mitte", table_ek_mid, 1.4),
                ("max", "Max", table_ek_max, 1.5),
            ]
            for column, (key, name, basis, default) in zip(st.columns(3), bands):
                with column:
                    st.session_state.setdefault(f"b2_factor_{key}", default)
                    factor = st.selectbox(
                        f"Faktor {name}", CASE_B_FACTORS,
                        format_func=lambda f: f"×{f:.1f}".replace(".", ","), key=f"b2_factor_{key}",
                    )
                    option = f"tab_{key}"
                    labels[option] = f"Tabelle {name} ×{factor:.1f}".replace(".", ",")
                    prices[option] = round_down_to_odd_price(basis * factor)
                    render_case_b_price_button(
                        option, f"Basis {format_eur(basis)}", prices[option],
                        ek_price, km, f"b_pick_tab_{key}",
                    )

            with st.expander("Eigene Zielmarge berechnen"):
                margin_pct = st.number_input(
                    "Zielmarge in % vom Verkaufspreis", min_value=0.0, max_value=99.99,
                    value=None, step=0.5, key="b_target_margin", placeholder="z. B. 25",
                )
                st.caption("Hier wird auf den kleinsten ungeraden Europreis aufgerundet, der die Zielmarge erreicht.")
                if margin_pct is not None:
                    labels["target"] = f"Zielmarge {margin_pct:g} %".replace(".", ",")
                    prices["target"] = case_b_target_price(ek_price, margin_pct)
                    render_case_b_price_button(
                        "target", labels["target"], prices["target"], ek_price, km, "b_pick_target",
                    )

        selected = st.session_state["b_selected_option"]
        selected_price = prices.get(selected)
        if selected_price is None or not case_b_can_offer(ek_price, selected_price):
            st.warning("Die bisherige Auswahl ist nicht mehr verfügbar. Bitte einen neuen Preis mindestens in Höhe des EK wählen.")
            return

        selected_label = labels[selected]
        st.caption(f"Aktive Auswahl · {selected_label}")
        available = [price for price in prices.values() if case_b_can_offer(ek_price, price)]
        render_confidence_box(
            min(available), max(available), "B-Modell (verfügbare Vorschläge)",
            expected_re_margin=selected_price - ek_price,
            expected_re_margin_label=case_b_margin_label(ek_price, selected_price),
            compact=True, show_hint=False,
        )
        if selected_price - ek_price < 49.0:
            st.warning("Die erwartete RE-Marge ist niedrig. Bitte den Preis vor Angebotsfreigabe prüfen.")

    with st.container(border=True):
        st.markdown("### 4. Empfehlung")
        render_recommendation_card(
            "Empfohlener Preis für das Angebot",
            selected_price,
            selected_label,
            f"Distanzklasse {distance_class} · EK {format_eur(ek_price)}",
            "b_recommendation",
        )
        st.markdown("**Kurze Herleitung**")
        st.write(f"Distanzklasse bei {km:.1f} km: **{distance_class}**")
        st.write(
            "Genutzte Sätze (EUR/km): "
            f"min {rates['min']:.2f}, mittel {rates['mittel']:.2f}, max {rates['max']:.2f}"
        )


def show_case_d():
    render_calculation_header("d", "D - Stückgut & Int. Express (EK+)")

    product_type = st.radio(
        "Produktart",
        ["Stückgut Inland", "Stückgut Ausland", "Int. Express"],
        index=None,
        format_func=lambda name: "Stückgut Inland (Möller)" if name == "Stückgut Inland" else name,
        horizontal=True,
        key="d_product_type",
    )
    if product_type is None:
        return
    input_col, result_col = st.columns([1.05, 1.15], gap="large")
    moeller_quote = None

    with input_col:
        st.markdown("### 1. Eingabe")
        with st.container(border=True):
            if product_type == "Stückgut Inland":
                try:
                    diesel = moeller_diesel_pct(load_pricing_config())
                    shipment, moeller_quote = read_moeller_inputs(diesel, A_MAIN_SITE_ADDRESS)
                except PricingConfigError as exc:
                    result_col.error(f"Preiseinstellungen konnten nicht geladen werden: {exc}")
                    return
                except TariffInputError as exc:
                    result_col.markdown("### 2. Ergebnis")
                    result_col.info(str(exc))
                    return
                ek_net = float(moeller_quote["total"])
                if shipment.actual < 100:
                    weight_class = "unter 100 kg"
                elif shipment.actual <= 200:
                    weight_class = "100 bis 200 kg"
                else:
                    weight_class = "über 200 kg"
                length_class = "ab 250 cm" if shipment.longest >= 250 else "unter 250 cm"
            else:
                st.markdown("**EK+ Richtwert**")
                ek_net = st.number_input(
                    "Einkaufspreis netto (EK)", min_value=0.0, step=10.0, format="%.2f", key="d_ek_net",
                )
                weight_col, length_col = st.columns(2, gap="large")
                weight_class = weight_col.selectbox(
                    "Gewichtsklasse", ["unter 100 kg", "100 bis 200 kg", "über 200 kg"], key="d_weight_class",
                )
                length_class = length_col.selectbox(
                    "Längenklasse", ["unter 250 cm", "ab 250 cm"], key="d_length_class",
                )

            st.markdown("**Feinjustierung**")
            adjustment_label = st.radio(
                "Feinjustierung",
                ["-30 %", "-20 %", "-10 %", "Standard", "+10 %", "+20 %", "+30 %"],
                index=3,
                horizontal=True,
                label_visibility="collapsed",
                key="d_adjustment_label",
                help="Wirkt nur auf den Aufschlag, nicht auf den EK.",
            )
            st.caption("Die Feinjustierung passt nur den empfohlenen Aufschlag an.")

    result = calculate_case_d_ek_plus(
        ek_net,
        product_type,
        weight_class,
        length_class,
        adjustment_label,
    )
    adjustment_pct = int(round((result["adjustment_factor"] - 1.0) * 100))
    adjustment_detail = "ohne Anpassung" if adjustment_pct == 0 else f"{adjustment_pct:+d} % auf den Aufschlag"
    ek_notice = get_case_d_ek_notice(ek_net)
    copy_text = (
        "Nochmals vielen Dank für Ihre Anfrage.\n\n"
        f"Gerne bieten wir Ihnen die Sendung für {format_eur(result['rounded_vk'])} netto an.\n\n"
        "Über Ihre Beauftragung würden wir uns sehr freuen!"
    )

    with result_col:
        st.markdown("### 2. Ergebnis")
        if moeller_quote is not None:
            render_moeller_costs(shipment, moeller_quote)
        if ek_notice == "missing_ek":
            st.warning("Bitte tragen Sie den Netto-EK ein, um einen Vorschlag berechnen zu können.")
        else:
            if ek_notice == "high_ek":
                st.warning(
                    "Hinweis: Bei einem Netto-EK über 500,00 € ist der Preis im "
                    "4-Augen-Prinzip bzw. mit Arijana oder Roman abzustimmen."
                )
            with st.container(border=True):
                render_recommendation_card(
                    "Empfohlener Kundenpreis (VK netto)" if moeller_quote is not None else "Empfohlener Preis für das Angebot",
                    result["rounded_vk"],
                    "EK+ Richtwert",
                    f"{result['product_type']} · {result['rule_tier']}",
                    "d_ek_plus",
                    copy_text=copy_text,
                    subline="Direkt als Angebotspreis verwendbar",
                    action_hint="Preis oder kurzen Angebotstext direkt kopierbar",
                )

            with st.expander("Kurze Herleitung", expanded=False):
                st.write(f"Produktart: **{result['product_type']}**")
                st.write(f"Gewichtsklasse: **{result['weight_class']}**")
                st.write(f"Längenklasse: **{result['length_class']}**")
                st.write(f"Regelstufe: **{result['rule_tier']}**")
                st.write(f"EK netto: **{format_eur(result['ek_net'])}**")
                st.write(f"Basisaufschlag: **{format_eur(result['base_markup'])}**")
                st.write(f"Produktart-Zuschlag: **{format_eur(result['product_surcharge'])}**")
                st.write(f"Feinjustierung: **{result['adjustment_label']}** ({adjustment_detail})")
                st.write(f"Verwendeter Aufschlag: **{format_eur(result['adjusted_markup'])}**")
                st.write(
                    f"Rundung: {format_eur(result['unrounded_vk'])} -> "
                    f"{format_eur(result['rounded_vk'])} "
                    "(abgerundet auf nächstniedrigeren Preis mit Endziffer 9)"
                )


def show_pricing_system_settings():
    """Render the server-side protected pricing administration view."""
    if get_user_role() != "admin":
        st.error("Kein Zugriff auf diese Seite.")
        st.stop()

    st.subheader("Preis- & Systemeinstellungen")
    try:
        pricing_config = load_pricing_config()
    except PricingConfigError as exc:
        st.error(f"Preiskonfiguration konnte nicht geladen werden: {exc}")
        return

    st.markdown("### Modus A – Selber fahren")
    st.caption("Basis- und Kilometerpreise gelten für A.1, der Stundenpreis für A.2.")
    hourly_rate = st.number_input(
        "Stundenpreis (EUR/h)", min_value=0.0, step=1.0, format="%.2f",
        value=case_a_hourly_rate(pricing_config), key="admin_a_hourly",
        help="A.2 berechnet Hin- und Rückfahrt plus 30 Minuten. Bei Hebebühne gilt zusätzlich der Faktor 1,20.",
    )
    vehicles = pricing_config["modes"]["A"]["vehicles"]

    transporter_col, liftgate_col = st.columns(2, gap="large")
    with transporter_col:
        with st.container(border=True):
            st.markdown("**Transporter**")
            transporter_base = st.number_input(
                "Basispreis (EUR)",
                min_value=0.0,
                step=0.50,
                format="%.2f",
                value=float(vehicles["transporter"]["base_price_eur"]),
                key="admin_a_transporter_base",
            )
            transporter_km = st.number_input(
                "Kilometerpreis (EUR/km)",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                value=float(vehicles["transporter"]["km_price_eur"]),
                key="admin_a_transporter_km",
            )
    with liftgate_col:
        with st.container(border=True):
            st.markdown("**Transporter mit Hebebühne**")
            liftgate_base = st.number_input(
                "Basispreis (EUR)",
                min_value=0.0,
                step=0.50,
                format="%.2f",
                value=float(vehicles["transporter_liftgate"]["base_price_eur"]),
                key="admin_a_liftgate_base",
            )
            liftgate_km = st.number_input(
                "Kilometerpreis (EUR/km)",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                value=float(vehicles["transporter_liftgate"]["km_price_eur"]),
                key="admin_a_liftgate_km",
            )

    st.markdown("### Modus D – Stückgut Inland (Möller)")
    diesel_pct = st.number_input(
        "Möller-Dieselzuschlag (%)", min_value=0.0, step=0.1, format="%.2f",
        value=moeller_diesel_pct(pricing_config), key="admin_d_moeller_diesel",
        help="Gilt für die Möller-Fracht einschließlich vergeblicher Abholung und erneuter Zustellung.",
    )

    updated_config = {
        **pricing_config,
        "modes": {
            **pricing_config["modes"],
            "D": {**pricing_config["modes"].get("D", {}), "moeller_diesel_pct": round(diesel_pct, 2)},
            "A": {
                **pricing_config["modes"]["A"],
                "hourly_price_eur": round(hourly_rate, 2),
                "vehicles": {
                    **vehicles,
                    "transporter": {
                        **vehicles["transporter"],
                        "base_price_eur": round(float(transporter_base), 2),
                        "km_price_eur": round(float(transporter_km), 2),
                    },
                    "transporter_liftgate": {
                        **vehicles["transporter_liftgate"],
                        "base_price_eur": round(float(liftgate_base), 2),
                        "km_price_eur": round(float(liftgate_km), 2),
                    },
                },
            },
        },
    }

    st.markdown("#### Vorschau Modus A für 92 km und 72 Minuten")
    transporter_preview = build_case_a_preview(updated_config, liftgate_required=False)
    liftgate_preview = build_case_a_preview(updated_config, liftgate_required=True)
    st.table(
        [
            {
                "Fahrzeug": "Transporter",
                "A.1 roh": format_eur(transporter_preview["price_a1_raw"]),
                "A.1 gerundet": format_eur(transporter_preview["price_a1_rounded"]),
                "A.2 gerundet": format_eur(transporter_preview["price_a2_rounded"]),
                "Untergrenze": format_eur(transporter_preview["lower_rounded"]),
                "Mittelwert": format_eur(transporter_preview["mid_rounded"]),
                "Obergrenze": format_eur(transporter_preview["upper_rounded"]),
            },
            {
                "Fahrzeug": "Transporter mit Hebebühne",
                "A.1 roh": format_eur(liftgate_preview["price_a1_raw"]),
                "A.1 gerundet": format_eur(liftgate_preview["price_a1_rounded"]),
                "A.2 gerundet": format_eur(liftgate_preview["price_a2_rounded"]),
                "Untergrenze": format_eur(liftgate_preview["lower_rounded"]),
                "Mittelwert": format_eur(liftgate_preview["mid_rounded"]),
                "Obergrenze": format_eur(liftgate_preview["upper_rounded"]),
            },
        ]
    )
    st.caption("Vorschau ohne Spritaufschlag.")

    change_comment = st.text_input(
        "Änderungskommentar (optional)",
        key="admin_pricing_change_comment",
        placeholder="Kurzer Grund für die Preisänderung",
    )
    if st.button("Preise speichern", type="primary", key="admin_save_pricing"):
        current_user_email = get_user_email()
        if not current_user_email:
            st.error("Preise konnten nicht gespeichert werden: Angemeldete E-Mail-Adresse fehlt.")
        else:
            try:
                save_pricing_config(updated_config, current_user_email, change_comment)
            except PermissionError:
                st.error("Kein Zugriff auf diese Seite.")
            except PricingConfigError as exc:
                st.error(f"Preise konnten nicht gespeichert werden: {exc}")
            else:
                st.success("Preiseinstellungen wurden gespeichert.")

    audit = pricing_config.get("audit", {})
    if audit.get("updated_at"):
        st.caption(
            f"Letzte Änderung: {audit['updated_at']} durch {audit.get('updated_by') or '-'}"
            + (f" · {audit['change_comment']}" if audit.get("change_comment") else "")
        )


def main():
    st.set_page_config(page_title="Versandwerk Preisrechner [intern]", layout="wide")
    configure_app_logger()

    render_login_gate()
    render_app_header()

    modes = [
        "A - Selbst fahren",
        "B - Extern vergeben",
        "C - Paketversand Deutschland",
        "D - Stückgut & Int. Express (EK+)",
    ]
    if get_user_role() == "admin":
        modes.append("Preis- & Systemeinstellungen")

    mode = st.radio(
        "Bitte Modus wählen",
        modes,
        key="vw_mode",
        horizontal=True,
        width="stretch",
        label_visibility="collapsed",
    )

    if mode == "A - Selbst fahren":
        show_case_a()
    elif mode == "B - Extern vergeben":
        show_case_b()
    elif mode == "C - Paketversand Deutschland":
        show_case_c()
    elif mode == "D - Stückgut & Int. Express (EK+)":
        show_case_d()
    else:
        show_pricing_system_settings()


if __name__ == "__main__":
    main()
