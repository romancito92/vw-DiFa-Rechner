import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import pricing_config
from config import SecretValue
from ui_moeller import ROUTES


def case_d():
    app = AppTest.from_string("from direktfahrt_rechner import show_case_d\nshow_case_d()")
    return app.run()


class ModeDTests(unittest.TestCase):
    def test_conditions_block_quote_until_confirmed(self):
        app = case_d()
        app.radio(key="d_product_type").set_value("Stückgut Inland").run()
        app.number_input(key="d_moeller_km").set_value(100.)
        app.number_input(key="d_moeller_piece_0_kg").set_value(150.)
        app.number_input(key="d_moeller_piece_0_h").set_value(100.)
        app.run()
        self.assertNotIn("d_moeller_suitable", [item.key for item in app.checkbox])
        self.assertTrue(any("transportsicher" in item.value for item in app.caption))
        self.assertTrue(app.metric)
        app.checkbox(key="d_moeller_side_loading").check().run()
        self.assertFalse(app.metric)
        app.checkbox(key="d_moeller_side_agreed").check().run()
        self.assertTrue(app.metric)
        app.number_input(key="d_moeller_piece_0_h").set_value(220.).run()
        self.assertFalse(app.metric)
        app.checkbox(key="d_moeller_height_registered").check().run()
        self.assertTrue(app.metric)
        app.checkbox(key="d_moeller_side_agreed").uncheck().run()
        self.assertFalse(app.metric)
        self.assertFalse(app.exception)

    def test_distance_uses_selected_route_and_resets_on_edit(self):
        with (patch.object(pricing_config, "get_pricing_config_backend", return_value="local"),
              patch("ui_moeller.get_ors_api_key", return_value=SecretValue("test-key", "test")),
              patch("ui_moeller.get_ors_distance_and_duration_robust", return_value=(559., 400.)) as routing):
            app = case_d()
            app.radio(key="d_product_type").set_value("Stückgut Inland").run()
            app.selectbox(key="d_moeller_route").set_value(ROUTES[3]).run()
            app.text_input(key="d_moeller_origin").set_value("24106").run()
            app.button(key="d_moeller_ors").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.number_input(key="d_moeller_km").value, 559.)
            origin, destination, _, profile = routing.call_args.args
            self.assertEqual(origin.postal_code, "24106")
            self.assertIn("35745 Herborn", destination)
            self.assertEqual(profile, "driving-hgv")
            app.text_input(key="d_moeller_origin").set_value("57072").run()
            self.assertIsNone(app.number_input(key="d_moeller_km").value)

    def test_route_change_and_manual_products(self):
        with patch.object(pricing_config, "get_pricing_config_backend", return_value="local"):
            app = case_d()
            self.assertFalse(app.number_input)
            product = app.radio(key="d_product_type")
            product.set_value("Stückgut Inland").run()
            self.assertEqual(app.selectbox(key="d_moeller_route").value, ROUTES[0])
            app.text_input(key="d_moeller_destination").set_value("83093").run()
            app.number_input(key="d_moeller_km").set_value(554.)
            app.number_input(key="d_moeller_piece_0_kg").set_value(92.)
            app.number_input(key="d_moeller_piece_0_h").set_value(80.).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, "119,04 €")
            self.assertTrue(any("199,00 €" in m.value for m in app.markdown))
            app.selectbox(key="d_moeller_route").set_value(ROUTES[1]).run()
            self.assertIsNone(app.number_input(key="d_moeller_km").value)
            self.assertFalse(app.metric)
            self.assertTrue(any("57072 Siegen" in e.value for e in app.caption))
            app.selectbox(key="d_moeller_route").set_value(ROUTES[2]).run()
            self.assertEqual(len(app.text_input), 2)
            app.selectbox(key="d_moeller_basis").set_value("Bestätigte Festfracht").run()
            app.number_input(key="d_moeller_fixed_amount").set_value(140.)
            app.radio(key="d_moeller_fuel_terms").set_value("Zuzüglich Diesel").run()
            self.assertEqual(app.metric[0].value, "172,90 €")
            app.radio(key="d_moeller_fuel_terms").set_value("Diesel bereits enthalten").run()
            self.assertEqual(app.metric[0].value, "140,00 €")
            self.assertEqual(app.selectbox(key="d_moeller_basis").options,
                             ["Tariftabelle (Möller 2026)", "Bestätigte Festfracht"])
            for name, price in [("Stückgut Ausland", "189,00 €"), ("Int. Express", "199,00 €")]:
                app.radio(key="d_product_type").set_value(name).run()
                app.number_input(key="d_ek_net").set_value(100.).run()
                self.assertFalse(app.exception)
                self.assertFalse(app.metric)
                self.assertTrue(any(price in m.value for m in app.markdown))

    def test_admin_changes_rate_for_dispatcher(self):
        with TemporaryDirectory() as directory:
            temp_config = Path(directory, "pricing_config.json")
            shutil.copyfile(pricing_config.PRICING_CONFIG_PATH, temp_config)
            with (patch.object(pricing_config, "PRICING_CONFIG_PATH", temp_config),
                  patch.object(pricing_config, "get_pricing_config_backend", return_value="local"),
                  patch.object(pricing_config, "get_role_for_email", return_value="admin"),
                  patch("direktfahrt_rechner.get_user_role", return_value="admin"),
                  patch("direktfahrt_rechner.get_user_email", return_value="admin@example.com")):
                admin = AppTest.from_string(
                    "from direktfahrt_rechner import show_pricing_system_settings\nshow_pricing_system_settings()",
                    default_timeout=90,
                ).run()
                admin.number_input(key="admin_d_moeller_diesel").set_value(19.)
                admin.number_input(key="admin_a_hourly").set_value(75.)
                admin.button(key="admin_save_pricing").click().run()
                self.assertFalse(admin.exception)
                self.assertTrue(admin.success)
                self.assertEqual(pricing_config.case_a_hourly_rate(pricing_config.load_pricing_config()), 75.)
                app = case_d()
                app.radio(key="d_product_type").set_value("Stückgut Inland").run()
                app.number_input(key="d_moeller_km").set_value(554.)
                app.number_input(key="d_moeller_piece_0_kg").set_value(92.)
                app.number_input(key="d_moeller_piece_0_h").set_value(80.).run()
                self.assertEqual(app.metric[0].value, "114,70 €")


if __name__ == "__main__":
    unittest.main()
