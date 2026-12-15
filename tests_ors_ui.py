import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from streamlit.testing.v1 import AppTest

from config import SecretValue
from ors_helpers import ORSError


class RoutingUITests(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(patch(
            "direktfahrt_rechner.get_ors_api_key", return_value=SecretValue("test-key", "test"),
        ))
        self.routing = self.enterContext(patch("direktfahrt_rechner.get_ors_distance_and_duration_robust"))
        self.enterContext(patch("pricing_config.get_pricing_config_backend", return_value="local"))
        self.enterContext(patch("direktfahrt_rechner.ensure_a_diesel_price_loaded"))

    def route_form(self, mode):
        app = AppTest.from_string(
            f"from direktfahrt_rechner import show_case_{mode}\nshow_case_{mode}()",
            default_timeout=15,
        ).run()
        app.text_input(key=f"{mode}_start_address").set_value("57072 Siegen")
        app.text_input(key=f"{mode}_target_address").set_value("57234 Wilnsdorf").run()
        self.assertFalse(app.exception)
        link = next(item.proto for item in app.get("link_button") if "Google Maps" in item.proto.label)
        params = parse_qs(urlparse(link.url).query)
        self.assertEqual(params["origin"], ["57072 Siegen"])
        self.assertEqual(params["destination"], ["57234 Wilnsdorf"])
        return app

    def test_self_drive_includes_approach_and_keeps_manual_values_on_failure(self):
        app = self.route_form("a")
        self.routing.side_effect = [(3.2, 8), (17.1, 21)]
        app.button(key="a_fetch_ors").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.number_input(key="a_km").value, 20.3)
        self.assertEqual(app.number_input(key="a_minutes").value, 29)
        segment = "Hauptstandort (Siegen) → Start"
        self.assertTrue(any(segment in item.value for item in app.caption))
        app.number_input(key="a_km").set_value(42.0).run()
        self.assertFalse(any("ORS" in item.value for item in app.success))
        self.routing.side_effect = ORSError(410, "Keine JSON-Antwort erhalten.")
        app.button(key="a_fetch_ors").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.number_input(key="a_km").value, 42.0)
        self.assertEqual(app.number_input(key="a_minutes").value, 29)
        self.assertTrue(any("abgeschaltet" in item.value for item in app.warning))
        self.assertTrue(any("HTTP 410" in item.value for item in app.code))
        self.assertFalse(any(segment in item.value for item in app.caption))
        app.toggle(key="a_include_hq_approach").set_value(False).run()
        self.assertFalse(any("abgeschaltet" in item.value for item in app.warning))
        self.routing.reset_mock()
        self.routing.side_effect = [(17.1, 21)]
        app.button(key="a_fetch_ors").click().run()
        self.routing.assert_called_once()
        self.assertEqual(app.number_input(key="a_km").value, 17.1)

    def test_external_route_uses_profile_and_clears_outdated_feedback(self):
        app = self.route_form("b")
        app.selectbox(key="b_ors_profile").set_value("driving-hgv").run()
        self.routing.return_value = (84.27, 70)
        app.button(key="b_fetch_ors").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.routing.call_args.args[-1], "driving-hgv")
        self.assertEqual(app.number_input(key="b_km").value, 84.3)
        self.assertTrue(any("84,3 km" in item.value for item in app.success))
        app.text_input(key="b_target_address").set_value("50825 Köln").run()
        self.assertFalse(any("84,3 km" in item.value for item in app.success))

    def test_missing_key_keeps_manual_entry_and_maps_available(self):
        self.api.return_value = SecretValue("", "missing")
        app = self.route_form("b")
        self.assertTrue(app.button(key="b_fetch_ors").disabled)
        self.assertFalse(app.number_input(key="b_km").disabled)
        self.routing.assert_not_called()


if __name__ == "__main__":
    unittest.main()
