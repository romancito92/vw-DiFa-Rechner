"""Regressionen für EXP-Sendungen oberhalb des 100-kg-Grundtarifs."""

import copy
import unittest

from streamlit.testing.v1 import AppTest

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


if __name__ == "__main__":
    unittest.main()
