"""Regression gegen alle 12 sichtbaren Sendungspositionen der 8 Belegausschnitte."""

import unittest
from decimal import Decimal
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from direktfahrt_rechner import calculate_case_d_ek_plus
from logic_moeller import Piece, calculate_failed_pickup, calculate_quote, measure_shipment, money
from ui_helpers import format_eur
from ui_moeller import ROUTES


# Maße und Bruttogewichte aus den Belegen, Preisbeträge je Sendung.
# Bei ausländischen Sendungen wird der vollständige Netto-EK manuell übernommen.
CASES = [
    dict(invoice="815155", route="Herborn → Ostróda (PL)", foreign=True,
         base="125.00", diesel="22", fuel="27.50", extra="0", net="152.50", vk=269),
    dict(invoice="815509", route="Herborn → Gerlingen", foreign=False, km=286, carrier="Abtragbares Packstück",
         kg=30, dimensions=(75, 56, 25), table="47.63", base="62.46", diesel="0", fuel="0.00",
         extra="0", net="62.46", vk=139, transport=0, destination="70839"),
    dict(invoice="815509", route="Noordwijkerhout (NL) → Kiel", foreign=True,
         base="127.00", diesel="22", fuel="27.94", extra="14", net="168.94", vk=319),
    dict(invoice="814222", route="Herborn → Bad Endorf", foreign=False, km=554, carrier="Europalette",
         kg=92, dimensions=(120, 80, 80), table="96.39", base="96.39", diesel="19", fuel="18.31",
         extra="0", net="114.70", vk=189, transport=0, destination="83093"),
    dict(invoice="814068", route="Schwerte → Siegen", foreign=False, km=96, carrier="Europalette",
         kg=346, dimensions=(166, 240, 68), table="187.81", base="140.00", diesel="19", fuel="26.60",
         extra="0", net="166.60", vk=309, transport=1, origin="58239"),
    dict(invoice="814068", route="Siegen → Iserlohn", foreign=False, km=95, carrier="Europalette",
         kg=335, dimensions=(166, 240, 68), table="187.81", base="140.00", diesel="19", fuel="26.60",
         extra="0", net="166.60", vk=309, transport=2, origin="57072", destination="58636"),
    dict(invoice="813939", route="Bonn → Siegen", foreign=False, km=100, carrier="Europalette",
         kg=346, dimensions=(166, 240, 68), table="187.81", base="140.00", diesel="20", fuel="28.00",
         extra="0", net="168.00", vk=309, transport=1, origin="53227"),
    dict(invoice="813939", route="Herborn → Skjern (DK)", foreign=True,
         base="193.97", diesel="0", fuel="0.00", extra="0", net="193.97", vk=349),
    dict(invoice="813939", route="Herborn → Ried (AT)", foreign=True,
         base="107.30", diesel="0", fuel="0.00", extra="0", net="107.30", vk=189),
    dict(invoice="823004", route="Kiel → Herborn", foreign=False, km=559, carrier="Europalette",
         kg=900, dimensions=(190, 60, 160), table="255.98", base="290.00", diesel="24.5", fuel="71.05",
         extra="12", fee="Abholavis", net="373.05", vk=519, transport=3, origin="24106"),
    dict(invoice="823001", route="Kiel · vergebliche Abholung", foreign=False, failed=True,
         base="35.00", diesel="24.5", fuel="8.58", extra="0", net="43.58"),
    dict(invoice="823309", route="Herborn → Bad Schmiedeberg", foreign=False, km=438, carrier="Einwegpalette",
         kg=140, dimensions=(100, 100, 20), table="95.15", base="95.15", diesel="23.5", fuel="22.36",
         extra="12", fee="Telefon-/E-Mail-Avis", net="129.51", vk=239, transport=0, destination="06905"),
]


class InvoiceTests(unittest.TestCase):
    def test_all_invoice_positions(self):
        for case in CASES:
            with self.subTest(invoice=case["invoice"], route=case["route"]):
                base, diesel, fuel, extra, net = (
                    Decimal(case[key]) for key in ("base", "diesel", "fuel", "extra", "net")
                )
                self.assertEqual(money(base * diesel / 100), fuel)
                self.assertEqual(base + fuel + extra, net)
                if case["foreign"]:
                    # Der vorhandene Auslandsfall erhält den vollständigen Beleg-EK.
                    weight = "über 200 kg" if "DK" in case["route"] or "NL" in case["route"] else "unter 100 kg"
                    if "PL" in case["route"]:
                        weight = "100 bis 200 kg"
                    result = calculate_case_d_ek_plus(float(net), "Stückgut Ausland", weight, "unter 250 cm", "Standard")
                    self.assertEqual(result["ek_net"], float(net))
                    self.assertEqual(result["rounded_vk"], case["vk"])
                    continue
                if case.get("failed"):
                    result = calculate_failed_pickup(diesel)
                else:
                    shipment = measure_shipment([Piece(case["carrier"], 1, case["kg"], *case["dimensions"])])
                    table = calculate_quote(shipment, case["km"], diesel)
                    self.assertEqual(table["freight"]["Grundfracht"], Decimal(case["table"]))
                    # Tabellenübereinstimmung wird unabhängig vom Festfrachtpfad geprüft.
                    fixed = base if base != Decimal(case["table"]) else None
                    result = calculate_quote(shipment, case["km"], diesel, fixed_freight=fixed,
                                             fees=[case["fee"]] if extra else [])
                self.assertEqual(result["diesel_fee"], fuel)
                self.assertEqual(result["total"], net)

    def test_full_visible_invoice_totals_and_vat(self):
        for invoice, net, vat, gross in [
            ("815155", "152.50", "28.98", "181.48"),
            ("815509", "231.40", "43.97", "275.37"),
            ("814222", "114.70", "21.79", "136.49"),
            ("814068", "333.20", "63.31", "396.51"),
            ("823004", "373.05", "70.88", "443.93"),
            ("823001", "43.58", "8.28", "51.86"),
        ]:
            with self.subTest(invoice=invoice):
                total = sum(Decimal(c["net"]) for c in CASES if c["invoice"] == invoice)
                self.assertEqual(total, Decimal(net))
                self.assertEqual(money(total * Decimal("0.19")), Decimal(vat))
                self.assertEqual(total + Decimal(vat), Decimal(gross))
        # 813939 zeigt Seite 1 von 2, daher nur die sichtbaren Positionen prüfen.
        self.assertEqual(sum(Decimal(c["net"]) for c in CASES if c["invoice"] == "813939"), Decimal("469.27"))

    def test_all_positions_through_dispatcher_form(self):
        for case in CASES:
            if case.get("failed"):
                # Historischer Nebenkostenbeleg bleibt in den Rechentests.
                # Der Disponent erhält keinen eigenen Vorab-Modus dafür.
                continue
            with self.subTest(invoice=case["invoice"], route=case["route"]):
                with (patch("direktfahrt_rechner.moeller_diesel_pct", return_value=float(case["diesel"])),
                      patch("ui_moeller.get_ors_api_key") as key):
                    key.return_value.value = ""
                    app = AppTest.from_string(
                        "from direktfahrt_rechner import show_case_d\nshow_case_d()", default_timeout=90
                    )
                    app.run()
                    product = "Stückgut Ausland" if case["foreign"] else "Stückgut Inland"
                    app.radio(key="d_product_type").set_value(product).run()
                    if case["foreign"]:
                        app.number_input(key="d_ek_net").set_value(float(case["net"]))
                        weight = "unter 100 kg"
                        if "PL" in case["route"]:
                            weight = "100 bis 200 kg"
                        if "NL" in case["route"] or "DK" in case["route"]:
                            weight = "über 200 kg"
                        app.selectbox(key="d_weight_class").set_value(weight).run()
                    else:
                        app.selectbox(key="d_moeller_route").set_value(ROUTES[case["transport"]]).run()
                        for part in ("origin", "destination"):
                            if part in case:
                                app.text_input(key="d_moeller_" + part).set_value(case[part]).run()
                        app.number_input(key="d_moeller_km").set_value(float(case["km"])).run()
                        app.selectbox(key="d_moeller_piece_0_carrier").set_value(case["carrier"]).run()
                        app.number_input(key="d_moeller_piece_0_kg").set_value(float(case["kg"]))
                        app.number_input(key=f"d_moeller_piece_0_{case['carrier']}_l").set_value(float(case["dimensions"][0]))
                        app.number_input(key=f"d_moeller_piece_0_{case['carrier']}_b").set_value(float(case["dimensions"][1]))
                        app.number_input(key="d_moeller_piece_0_h").set_value(float(case["dimensions"][2]))
                        if Decimal(case["extra"]):
                            app.multiselect(key="d_moeller_fees").set_value([case["fee"]])
                        app.run()
                        self.assertFalse(app.exception)
                        table_net = {
                            "Herborn → Gerlingen": "47.63", "Herborn → Bad Endorf": "114.70",
                            "Schwerte → Siegen": "223.49", "Siegen → Iserlohn": "223.49",
                            "Bonn → Siegen": "225.37", "Kiel → Herborn": "330.70",
                            "Herborn → Bad Schmiedeberg": "129.51",
                        }
                        self.assertEqual(app.metric[0].value, format_eur(Decimal(table_net[case["route"]])))
                        if case["base"] != case["table"]:
                            app.selectbox(key="d_moeller_basis").set_value("Bestätigte Festfracht").run()
                            app.number_input(key="d_moeller_fixed_amount").set_value(float(case["base"]))
                            app.radio(key="d_moeller_fuel_terms").set_value("Zuzüglich Diesel").run()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)
                    if not case["foreign"]:
                        self.assertEqual(app.metric[0].value, format_eur(Decimal(case["net"])))
                    if "vk" in case:
                        self.assertTrue(any(format_eur(case["vk"]) in m.value for m in app.markdown))


if __name__ == "__main__":
    unittest.main()
