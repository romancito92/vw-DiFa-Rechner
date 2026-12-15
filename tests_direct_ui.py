"""Regressionen für die Angebotsauswahl und das Zurücksetzen."""

import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from config import SecretValue
from logic_direct import calculate_case_b_ek, case_b_can_offer, case_b_target_price


def calculator(mode):
    return AppTest.from_string(
        f"from direktfahrt_rechner import show_case_{mode}\nshow_case_{mode}()",
        default_timeout=10,
    ).run()


def recommendations(app):
    return [m.value for m in app.markdown if "vw-reco-price" in m.value]


class PriceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("direktfahrt_rechner.get_ors_api_key", return_value=SecretValue("", "test")))

    def test_factors_and_target_margin(self):
        self.assertEqual(calculate_case_b_ek(200), {
            "EK x 1,2": 239, "EK x 1,3": 259, "EK x 1,4": 279, "EK x 1,5": 299,
        })
        self.assertEqual(calculate_case_b_ek(45)["EK x 1,4"], 63)
        self.assertFalse(case_b_can_offer(200, 155))
        self.assertTrue(case_b_can_offer(199, 199))
        self.assertFalse(case_b_can_offer(199.01, 199))
        self.assertEqual(case_b_target_price(200, 25), 267)
        self.assertEqual(case_b_target_price(200.25, 25), 267)
        self.assertEqual(case_b_target_price(200.26, 25), 269)
        with self.assertRaises(ValueError):
            case_b_target_price(200, 100)

    def test_below_cost_disabled_and_offer_removed_after_ek_change(self):
        app = calculator("b")
        self.assertTrue(app.button(key="b_pick_tab_min").disabled)
        self.assertIn("155,00", app.button(key="b_pick_tab_min").label)
        self.assertIn("279,00", recommendations(app)[0])
        app.button(key="b_pick_tab_mid").click().run()
        self.assertIn("229,00", recommendations(app)[0])
        app.number_input(key="b_ek_price").set_value(229.01).run()
        self.assertFalse(app.exception)
        self.assertTrue(app.button(key="b_pick_tab_mid").disabled)
        self.assertFalse(recommendations(app))
        self.assertFalse(app.get("iframe"))
        app.button(key="b_pick_ek_15").click().run()
        self.assertIn("EK ×1,5", recommendations(app)[0])
        self.assertTrue(app.get("iframe"))
        app.number_input(key="b_ek_price").set_value(0.0).run()
        self.assertFalse(app.exception)
        self.assertFalse(recommendations(app))

    def test_target_price_and_reset(self):
        app = calculator("b")
        app.button(key="b_pick_ek_12").click().run()
        self.assertIn("239,00", recommendations(app)[0])
        app.number_input(key="b_ek_price").set_value(240.0)
        app.number_input(key="b_target_margin").set_value(25.0)
        app.selectbox(key="b2_factor_min").set_value(1.2).run()
        app.button(key="b_pick_target").click().run()
        self.assertIn("321,00", recommendations(app)[0])
        app.button(key="reset_b").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.number_input(key="b_ek_price").value, 200.0)
        self.assertIsNone(app.number_input(key="b_target_margin").value)
        self.assertEqual(app.selectbox(key="b2_factor_min").value, 1.3)
        self.assertIn("EK ×1,4", recommendations(app)[0])
        self.assertIn("279,00", recommendations(app)[0])

    def test_reset_d_clears_product_and_previous_ek(self):
        app = calculator("d")
        app.radio(key="d_product_type").set_value("Int. Express").run()
        app.number_input(key="d_ek_net").set_value(420.0).run()
        self.assertTrue(recommendations(app))
        app.button(key="reset_d").click().run()
        self.assertFalse(app.exception)
        self.assertIsNone(app.radio(key="d_product_type").value)
        self.assertFalse(recommendations(app))
        self.assertNotIn("d_ek_net", app.session_state)


if __name__ == "__main__":
    unittest.main()
