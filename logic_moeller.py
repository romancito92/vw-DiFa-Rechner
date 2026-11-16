"""Möller, National 2026. Beträge in EUR netto, Maße je Packstück in cm."""

import csv
from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path


D = Decimal
DATA = Path(__file__).with_name("data")
CARRIERS = ("Europalette", "Halbpalette", "Gitterbox", "Einwegpalette", "Sonstiger Stellplatz", "Abtragbares Packstück")
FLAT_FEES = {
    "Abholavis": D("12"), "Fahreravis": D("12"), "Telefon-/E-Mail-Avis": D("12"), "Avis Logistikportal": D("16.50"),
    "Postversand der Rechnung": D("5"), "ADR": D("15"), "Manuelle Auftragserfassung": D("10"),
    "Ablieferbeleg (Kopie)": D("4.50"), "BSB (Brutto-Schadensbearbeitung)": D("1"),
    "Saisonzuschlag (4-Tage-Woche)": D("3"), "Hamburger Packschuppen": D("14.50"),
}
APPOINTMENTS = ("Standard", "Fixtermin", "Next Day bis 16 Uhr", "OEC 12 Uhr", "OEC 10 Uhr")
FAILED_PICKUP = D(35)


class TariffInputError(ValueError):
    """Es fehlen Angaben oder die Offerte deckt die Sendung nicht ab."""


def money(value):
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def number(value, label, *, allow_zero=False):
    if value is None:
        raise TariffInputError(f"Bitte {label} eingeben.")
    num = D(str(value))
    if not num.is_finite() or num < 0 or (num == 0 and not allow_zero):
        raise TariffInputError(f"Bitte {label} prüfen.")
    return num


@lru_cache(maxsize=1)
def load_rates():
    with (DATA / "moeller_national_2026.csv").open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        weights = [int(cell) for cell in next(rows)[1:]]
        rates = {int(km): tuple(map(D, prices)) for km, *prices in rows}
    with (DATA / "moeller_erneute_zustellung_2026.csv").open(encoding="utf-8", newline="") as stream:
        repeat_rates = {int(r["bis_kg"]): D(r["fracht_eur"]) for r in csv.DictReader(stream)}
    return weights, rates, repeat_rates


def band(value, limits, label):
    index = bisect_left(limits, value)
    if index == len(limits):
        raise TariffInputError(f"{label} außerhalb der Tariftafel. Bitte bei Möller anfragen.")
    return limits[index]


@dataclass(frozen=True)
class Piece:
    carrier: str
    count: int
    kg: float | None
    length: float | None
    width: float | None
    height: float | None


@dataclass
class Shipment:
    actual: Decimal = D(0)
    carrier_min: Decimal = D(0)
    volume: Decimal = D(0)
    area: Decimal = D(0)
    spaces: Decimal = D(0)
    longest: Decimal = D(0)
    tallest: Decimal = D(0)
    euros: int = 0
    cages: int = 0

    @property
    def ldm(self):
        return self.area / D("2.4")

    @property
    def basic_weight(self):
        area_min = self.area * 200 if self.area >= 1 else D(0)
        return max(self.actual, self.carrier_min, self.volume * 200, area_min)

    def ldm_minimum(self, *, redelivery=False):
        if self.ldm >= 3:
            return D(1200)
        if self.ldm >= 2:
            return D(800 if redelivery else 1000)
        return D(0)


def measure_shipment(pieces, liftgate=False):
    shipment = Shipment()
    if not pieces:
        raise TariffInputError("Bitte mindestens ein Packstück erfassen.")
    for i, p in enumerate(pieces, 1):
        if p.carrier not in CARRIERS or not isinstance(p.count, int) or p.count < 1:
            raise TariffInputError(f"Packstückposition {i}: Ladungsträger und Anzahl prüfen.")
        kg = number(p.kg, f"Bruttogewicht für Position {i}")
        length = number(p.length, f"Länge für Position {i}")
        width = number(p.width, f"Breite für Position {i}")
        height = D(175) if p.height is None else number(p.height, f"Höhe für Position {i}")
        if max(length, width) > 250 or height > 240:
            raise TariffInputError(f"Position {i} überschreitet 250 cm Stücklänge oder 240 cm Höhe. Bitte anfragen.")
        limit = 1000 if liftgate else 2000
        if kg > limit:
            raise TariffInputError(f"Position {i} überschreitet {limit} kg je Packstück. Bitte bei Möller anfragen.")
        area = length * width / 10000
        spaces = area / D("0.96")
        # Typisierte Ladungsträger haben eigene Mindestgewichte, sonstige
        # Stellplätze werden pro Einheit auf volle Europalettenplätze aufgerundet.
        if p.carrier == "Halbpalette":
            minimum = D(75)
        elif p.carrier in ("Europalette", "Gitterbox"):
            minimum = D(200)
        elif p.carrier == "Sonstiger Stellplatz":
            spaces = spaces.to_integral_value(rounding=ROUND_CEILING)
            minimum = spaces * 200
        else:
            minimum = D(0)
        shipment.actual += kg * p.count
        shipment.carrier_min += minimum * p.count
        shipment.area += area * p.count
        shipment.volume += area * height / 100 * p.count
        shipment.spaces += spaces * p.count
        shipment.longest = max(shipment.longest, length, width)
        shipment.tallest = max(shipment.tallest, height)
        if p.carrier == "Europalette":
            shipment.euros += p.count
        if p.carrier == "Gitterbox":
            shipment.cages += p.count
    if shipment.ldm > D("3.2") or shipment.spaces > 8:
        raise TariffInputError("Mehr als 3,2 Lademeter oder 8 Stellplätze je Empfänger. Bitte bei Möller anfragen.")
    return shipment


def total_costs(freight, diesel_pct, extras, included_freight=D(0)):
    diesel = number(diesel_pct, "gültigen Möller-Dieselzuschlag (%)", allow_zero=True)
    freight_total = sum(freight.values())
    diesel_basis = freight_total - included_freight
    diesel_fee = money(diesel_basis * diesel / 100)
    return dict(freight=freight, diesel_pct=diesel, diesel_fee=diesel_fee, diesel_basis=diesel_basis,
                extras=extras, total=freight_total + diesel_fee + sum(extras.values()))


def calculate_failed_pickup(diesel_pct):
    return total_costs({"Vergebliche Abholung": FAILED_PICKUP}, diesel_pct, {})


def calculate_quote(shipment, km, diesel_pct, *, fees=(), appointment="Standard", euro_exchange=0, cage_exchange=0,
                    cash_on_delivery=0, insurance_value=None, failed_pickup=False, redelivery=False,
                    fixed_freight=None, diesel_included=False,
                    side_loading=False, side_loading_agreed=False, height_registered=False):
    if side_loading and not side_loading_agreed:
        raise TariffInputError("Seitliche Be- oder Entladung bitte zuerst mit Möller abstimmen.")
    if shipment.tallest >= 220 and not height_registered:
        raise TariffInputError("Sendungen ab 220 cm Höhe müssen bei Möller schriftlich angemeldet sein.")
    weights, rates, repeat_rates = load_rates()
    ldm_kg = shipment.ldm_minimum()
    chargeable = max(shipment.basic_weight, ldm_kg)
    km_band = kg_band = None
    if fixed_freight is None:
        distance = number(km, "Entfernung zwischen Abholung und Zustellung")
        km_band = band(distance, list(rates), "Entfernung")
        kg_band = band(chargeable, weights, "Frachtpflichtiges Gewicht")
        base = rates[km_band][weights.index(kg_band)]
        freight = {"Grundfracht": base}
    else:
        base = money(number(fixed_freight, "bestätigte Netto-Festfracht"))
        freight = {"Bestätigte Festfracht": base}
    if failed_pickup:
        freight["Vergebliche Abholung"] = FAILED_PICKUP
    if redelivery:
        # Das gesonderte Blatt nennt ab 2 ldm 800 kg statt 1.000 kg.
        repeat_ldm = shipment.ldm_minimum(redelivery=True)
        repeat_band = band(max(shipment.basic_weight, repeat_ldm), list(repeat_rates), "Gewicht für erneute Zustellung")
        freight["Erneute Zustellung"] = repeat_rates[repeat_band]
    extras = {name: FLAT_FEES[name] for name in fees}
    for count, available, rate, label in ((euro_exchange, shipment.euros, D(10), "Europalettentausch"),
                                          (cage_exchange, shipment.cages, D("12.5"), "Gitterboxtausch")):
        if not isinstance(count, int) or not 0 <= count <= available:
            raise TariffInputError(f"Anzahl für {label} prüfen.")
        if count:
            extras[label] = count * rate
    if appointment == "Fixtermin":
        extras[appointment] = D(18)
    elif appointment != "Standard":
        tier = band(chargeable, [200, 400, 2500], "Gewicht für Terminoption")
        amounts = {"Next Day bis 16 Uhr": (24, 24, 24), "OEC 12 Uhr": (26, 40, 47), "OEC 10 Uhr": (63, 103, 120)}
        extras[appointment] = D(amounts[appointment][(200, 400, 2500).index(tier)])
    cod = number(cash_on_delivery, "Nachnahmebetrag", allow_zero=True)
    if cod:
        extras["Nachnahmeprovision"] = max(D(20), money(cod * D("0.015")))
    if insurance_value is not None:
        value = number(insurance_value, "Warenwert")
        if value >= 50000:
            raise TariffInputError("Versicherung ab 50.000 € Warenwert bitte bei Möller anfragen.")
        extras["Versicherung inkl. Bearbeitung und Versicherungssteuer"] = money((D("2.98") + 25) * D("1.19"))
    included_freight = base if fixed_freight is not None and diesel_included else D(0)
    return dict(km_band=km_band, kg_band=kg_band, chargeable=chargeable, ldm_kg=ldm_kg,
                **total_costs(freight, diesel_pct, extras, included_freight))
