"""Lokale PLZ-Suche und Übernahme in die verschiedenen Kalkulationen."""

import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from streamlit.testing.v1 import AppTest

from config import SecretValue
from location_candidates import get_de_postal_code_candidates
from postal_autofill import is_local_search, postal_directory, postcode_value, selected_place


class PostalAutofillTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "JavaScript-Test benötigt Node.js")
    def test_browser_search(self):
        source = Path(__file__).with_name("assets").joinpath("postal_autofill.js").read_text(encoding="utf-8")
        # Die Suchfunktionen mit der echten Ortsliste ohne Browser ausführen.
        checks = r"""
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
const rows = directory(readFileSync(0, "utf8"));
const find = (text, street = true) => suggestions(rows, text, street).labels;
assert.deepEqual(find("57"), []);
assert.deepEqual(find("5707").slice(0, 3), ["57072 Siegen", "57074 Siegen", "57076 Siegen"]);
assert.deepEqual(find("SiEgEn"), ["57072 Siegen", "57074 Siegen", "57076 Siegen", "57078 Siegen", "57080 Siegen"]);
assert.deepEqual(find("Siegen 57074"), ["57074 Siegen"]);
assert.deepEqual(find("57074 Sie"), ["57074 Siegen"]);
assert.deepEqual(find("33397"), ["33397 Rietberg"]);
assert.deepEqual(find("Wilns", false), ["57234 Wilnsdorf"]);
assert.deepEqual(find("Koeln"), find("Köln"));
assert.ok(find("Koeln").includes("50825 Köln"));
assert.ok(find("01067").includes("01067 Dresden Friedrichstadt"));
assert.deepEqual(find("Rüschfeld 161"), []);
assert.deepEqual(find("Rüschfeld 161, 33397", false), []);
assert.deepEqual(suggestions(rows, "Rüschfeld 161, 33397", true),
    {prefix: "Rüschfeld 161, ", labels: ["33397 Rietberg"]});
assert.deepEqual(suggestions(rows, "Bochumer Str. 1 Wilns", true),
    {prefix: "Bochumer Str. 1 ", labels: ["57234 Wilnsdorf"]});
"""
        result = subprocess.run(
            ["node", "--input-type=module", "-e", source + checks],
            input=postal_directory().encode("utf-8"), capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))

    def test_postcode_and_place_validation(self):
        self.assertEqual(postcode_value(" 01067 "), "01067")
        self.assertEqual(postcode_value("57462 Olpe"), "57462")
        for value in ("5707", "123456", "57072 Olpe", "Straße 3, 57072 Siegen", "00000 Testort"):
            self.assertEqual(postcode_value(value), "")
        self.assertTrue(is_local_search("5707"))
        self.assertTrue(is_local_search("Koeln"))
        self.assertFalse(is_local_search("Rüschfeld 161, 33397 Rietberg"))
        self.assertIsNone(get_de_postal_code_candidates("Rüschfeld, 33397 Rietberg"))
        self.assertIsNone(get_de_postal_code_candidates("Rüschfeld 161, 33397 Rietberg"))
        self.assertNotEqual(selected_place("01067 Dresden").coordinates,
                            selected_place("01067 Dresden Friedrichstadt").coordinates)

    def test_route_uses_district_and_preserves_street(self):
        with (
            patch("direktfahrt_rechner.get_ors_api_key", return_value=SecretValue("test", "test")),
            patch("direktfahrt_rechner.get_location_candidates", return_value=[]) as lookup,
            patch("direktfahrt_rechner.get_ors_distance_and_duration_robust", return_value=(99, 60)) as route,
        ):
            app = AppTest.from_string("from direktfahrt_rechner import show_case_b\nshow_case_b()").run()
            app.text_input(key="b_start_address").set_value("Siegen")
            app.text_input(key="b_target_address").set_value("5707").run()
            app.text_input(key="b_start_address").set_value("57074 Siegen")
            app.text_input(key="b_target_address").set_value("01067 Dresden Friedrichstadt").run()
            app.button(key="b_fetch_ors").click().run()
            self.assertFalse(app.exception)
            lookup.assert_not_called()
            start, target, *_ = route.call_args.args
            self.assertEqual(start.postal_code, "57074")
            self.assertEqual(target.locality, "Dresden Friedrichstadt")
            self.assertEqual(target.coordinates, (13.7172, 51.0587))
            address = "Rüschfeld 161, 33397 Rietberg"
            app.text_input(key="b_target_address").set_value(address).run()
            lookup.assert_called_once_with(address, "test")
            maps = next(link.proto.url for link in app.get("link_button") if "Google Maps" in link.proto.label)
            self.assertEqual(parse_qs(urlparse(maps).query)["destination"], [address])

    def test_pickup_area_and_reset(self):
        app = AppTest.from_string("from direktfahrt_rechner import show_case_c\nshow_case_c()").run()
        app.text_input(key="c_pickup_postal_code").set_value("57462 Olpe").run()
        self.assertTrue(any("Abholgebiet laut PLZ: B" in item.value for item in app.caption))
        app.button(key="reset_c").click().run()
        self.assertEqual(app.text_input(key="c_pickup_postal_code").value, "57072")

    def test_moeller_district_does_not_require_second_selection(self):
        app = AppTest.from_string(
            "from ui_moeller import domestic_postcode\n"
            "import streamlit as st\n"
            "st.session_state['place'] = domestic_postcode('Ziel-PLZ', 'd_moeller_destination')"
        ).run()
        app.text_input(key="d_moeller_destination").set_value("01067 Dresden Friedrichstadt").run()
        self.assertFalse(app.exception)
        self.assertFalse(app.selectbox)
        self.assertEqual(app.session_state["place"].locality, "Dresden Friedrichstadt")


if __name__ == "__main__":
    unittest.main()
