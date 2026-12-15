"""Tarife und Eingaben für Paketversand mit EXP und LZ48."""

import copy
import unittest
from itertools import permutations

from streamlit.testing.v1 import AppTest

from direktfahrt_rechner import get_case_c_exp_deku_reasons
from logic_parcel import (
    calculate_case_c_tariff,
    evaluate_carrier_eligibility,
    evaluate_shipment_eligibility,
    load_parcel_config,
)
from ui_helpers import build_case_c_price_rows


def piece(weight, length=49.0, width=30.0, height=20.0):
    return dict(weight_kg=weight, length_cm=length, width_cm=width, height_cm=height)


class ParcelWeightTests(unittest.TestCase):
    def setUp(self):
        self.cfg = load_parcel_config()

    def quote(self, pieces, tariff="EXP", area="A", cfg=None):
        return calculate_case_c_tariff(
            self.cfg if cfg is None else cfg,
            tariff,
            pieces,
            [],
            "standard",
            0.0,
            late_pickup_ctx={"pickup_area": area},
        )

    def test_12_packages_at_9_8_kg(self):
        pieces = [piece(9.8) for _ in range(12)]
        self.assertEqual(evaluate_shipment_eligibility(self.cfg, "DE", pieces, False, False), ([], []))
        self.assertEqual(evaluate_carrier_eligibility(self.cfg, "EXP", pieces), [])
        result = self.quote(pieces, area="C")
        self.assertAlmostEqual(sum(m["billable_weight"] for m in result["piece_metrics"]), 117.6)
        self.assertEqual(result["base_total"], 226.0)
        self.assertEqual(result["matched_bands"], [100.0])
        self.assertEqual(result["carrier_surcharge_breakdown"], [("Sendungsgewicht über 100 kg", 35.2)])
        self.assertEqual(result["pickup_area_fee"], 25.0)
        self.assertAlmostEqual(result["total"], 286.2)
        rows = build_case_c_price_rows(result)
        self.assertIn(("Sonderzuschlag: Sendungsgewicht über 100 kg", 35.2), rows)
        self.assertAlmostEqual(sum(amount for _, amount in rows[:-1]), rows[-1][1])
        # UPS bekommt ohne hinterlegte Tariffortschreibung weiterhin keinen Preis.
        self.assertIsNone(self.quote(pieces, tariff="LZ48"))

    def test_shipment_weight_boundaries(self):
        for total_weight, expected in [
            (95.0, 208.0), (100.0, 226.0), (100.1, 226.2),
            (118.0, 262.0), (199.9, 425.8), (200.0, 426.0),
        ]:
            with self.subTest(total_weight=total_weight):
                result = self.quote([piece(total_weight / 10) for _ in range(10)])
                self.assertIsNotNone(result)
                self.assertAlmostEqual(result["total"], expected)
        self.assertIsNone(self.quote([piece(20.01) for _ in range(10)]))

    def test_volume_weight_also_drives_shipment_surcharge(self):
        result = self.quote([piece(1.0, length=100.0, width=50.0, height=20.0) for _ in range(6)])
        self.assertEqual(sum(m["billable_weight"] for m in result["piece_metrics"]), 120.0)
        self.assertAlmostEqual(result["total"], 266.0)
        self.assertEqual(result["carrier_surcharge_total"], 40.0)

    def test_non_conveyable_service_is_separate_from_shipment_surcharge(self):
        result = self.quote([piece(60.0), piece(60.0)])
        self.assertAlmostEqual(result["total"], 314.0)  # 226 + 40 + 2 * 24
        # Direkter Logiktest: auch ein >100-kg-Packstück darf kein doppeltes Mehrgewicht erzeugen.
        single_piece = self.quote([piece(120.0)])
        self.assertAlmostEqual(single_piece["total"], 298.0)  # 226 + 40 + 32
        self.assertIn(("Nichtbandservice >100kg", 32.0), single_piece["carrier_surcharge_breakdown"])
        # Die operativen Einzelpackstück-Limits bleiben bestehen.
        self.assertTrue(evaluate_carrier_eligibility(self.cfg, "EXP", [piece(120.0)]))

    def test_missing_extra_rate_does_not_produce_flat_price(self):
        cfg = copy.deepcopy(self.cfg)
        del cfg["carrier_specific_surcharges"]["EXP"]["over_100kg_additional_eur_per_kg"]
        self.assertIsNone(self.quote([piece(20.0) for _ in range(6)], cfg=cfg))

    def test_12_package_quote_and_surcharge_are_visible_in_ui(self):
        app = AppTest.from_string(
            "import streamlit as st\n"
            "from direktfahrt_rechner import show_case_c\n"
            "st.session_state['c_piece_ids'] = list(range(12))\n"
            "st.session_state['c_piece_next_id'] = 12\n"
            "st.session_state['c_pickup_postal_code'] = '10115'\n"
            "st.session_state['c_piece_initial_values'] = {\n"
            "    i: dict(weight_kg=9.8, length_cm=49., width_cm=30., height_cm=20.)\n"
            "    for i in range(12)\n"
            "}\n"
            "show_case_c()\n",
            default_timeout=30,
        ).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("286,20" in item.value for item in app.markdown))
        price_table = app.table[0].value
        surcharge = price_table[price_table["Baustein"] == "Sonderzuschlag: Sendungsgewicht über 100 kg"]
        self.assertEqual(surcharge["Betrag"].tolist(), ["35,20 €"])


class ParcelDimensionTests(unittest.TestCase):
    def test_longest_side_in_any_field(self):
        cfg = load_parcel_config()
        for tariff, longest, expected in [
            ("EXP", 280, 57.0), ("EXP", 281, 102.0), ("EXP", 309, 102.0),
            ("EXP", 310, 122.0), ("LZ48", 120, 57.2), ("LZ48", 130, 87.2),
        ]:
            for dims in set(permutations((longest, 10, 10))):
                with self.subTest(tariff=tariff, dims=dims):
                    pieces = [piece(5, *dims)]
                    self.assertFalse(evaluate_carrier_eligibility(cfg, tariff, pieces))
                    result = calculate_case_c_tariff(cfg, tariff, pieces, [], "standard", 0)
                    self.assertAlmostEqual(result["total"], expected)
                    self.assertEqual(bool(get_case_c_exp_deku_reasons(cfg, pieces, False)), longest > 270)

    def test_rotated_pieces_share_the_same_overlength_band(self):
        cfg = load_parcel_config()
        pieces = [piece(5, *dims) for dims in permutations((281, 10, 9))]
        result = calculate_case_c_tariff(cfg, "EXP", pieces, [], "standard", 0)
        fees = [v for k, v in result["carrier_surcharge_breakdown"] if "Überlänge" in k]
        self.assertEqual(fees, [45 + 5 * 15])
        for dims in permutations((351, 10, 9)):
            reasons = evaluate_carrier_eligibility(cfg, "EXP", [piece(5, *dims)])
            self.assertTrue(any("Tarifanfrage" in reason for reason in reasons))


class CollectionTests(unittest.TestCase):
    def test_waiver_and_late_pickup_only_once_per_collection(self):
        cfg = load_parcel_config()
        for count, exp_fee, lz48_fee in [(1, 15, 15), (2, 0, 15), (3, 0, 0), (5, 0, 0)]:
            for tariff, area_fee in [("EXP", exp_fee), ("LZ48", lz48_fee)]:
                for late in (False, True):
                    with self.subTest(count=count, tariff=tariff, late=late):
                        ctx = dict(pickup_area="B", shipment_count=count, is_late_pickup=late,
                                   pickup_window="17:00-18:00")
                        result = calculate_case_c_tariff(cfg, tariff, [piece(2), piece(2)], [], "standard", 0,
                                                         late_pickup_ctx=ctx)
                        self.assertEqual(result["pickup_area_fee"], area_fee)
                        self.assertEqual(result["late_pickup_fee"], 35 + (count - 1) * 5 if late else 0)
                        rows = build_case_c_price_rows(result)
                        self.assertAlmostEqual(sum(v for _, v in rows[:-1]), result["total"])

    def test_three_shipments_ui_and_reset(self):
        app = AppTest.from_string("from direktfahrt_rechner import show_case_c\nshow_case_c()").run()
        app.text_input(key="c_pickup_postal_code").set_value("57462")
        app.number_input(key="c_shipment_count").set_value(3).run()
        self.assertFalse(app.exception)
        for table in app.table:
            self.assertNotIn("Abholgebiet", table.value.to_string())
        app.checkbox(key="c_late_pickup_required").check().run()
        self.assertEqual(len(app.table), 2)
        for table in app.table:
            rows = table.value
            self.assertEqual(rows[rows["Baustein"].str.contains("2 weitere Sendungen")]["Betrag"].tolist(),
                             ["10,00 €"])
        app.button(key="c_add_piece_after_0").click().run()
        app.button(key="reset_c").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_input(key="c_pickup_postal_code").value, "57072")
        self.assertEqual(app.number_input(key="c_shipment_count").value, 1)
        self.assertFalse(app.checkbox(key="c_late_pickup_required").value)
        self.assertEqual(app.session_state["c_piece_ids"], [0])


if __name__ == "__main__":
    unittest.main()
