import unittest
from decimal import Decimal

from logic_moeller import Piece, Shipment, TariffInputError, calculate_failed_pickup, calculate_quote, measure_shipment


def pallet(kg=150, count=1, height=100):
    return Piece("Europalette", count, kg, 120, 80, height)


class MoellerTariffTests(unittest.TestCase):
    def test_conditions_and_registration(self):
        shipment = measure_shipment([pallet()])
        for conditions in [dict(side_loading=True)]:
            with self.assertRaises(TariffInputError):
                calculate_quote(shipment, 100, 23.5, **conditions)
        self.assertEqual(calculate_quote(shipment, 100, 23.5, side_loading=True,
                                         side_loading_agreed=True)["total"], Decimal("93.40"))
        for height in (220, 240):
            tall = measure_shipment([pallet(height=height)])
            with self.assertRaises(TariffInputError):
                calculate_quote(tall, 100, 23.5)
            self.assertGreater(calculate_quote(tall, 100, 23.5, height_registered=True)["total"], 0)
        self.assertGreater(calculate_quote(measure_shipment([pallet(height=219.99)]), 100, 23.5)["total"], 0)

    def test_all_minimum_weight_bases(self):
        for piece, expected in [
            (Piece("Halbpalette", 2, 10, 80, 60, 10), "150"),
            (Piece("Europalette", 2, 10, 120, 80, 10), "400"),
            (Piece("Gitterbox", 1, 10, 120, 80, 10), "200"),
            (Piece("Einwegpalette", 1, 140, 100, 100, 20), "200"),
            (Piece("Einwegpalette", 1, 140, 100, 100, 200), "400"),
            (Piece("Einwegpalette", 1, 500, 100, 100, 20), "500"),
            (Piece("Einwegpalette", 1, 10, 240, 200, 20), "1000"),
            (Piece("Einwegpalette", 2, 10, 200, 180, 20), "1440"),
        ]:
            with self.subTest(piece=piece):
                quote = calculate_quote(measure_shipment([piece]), 100, 23.5)
                self.assertEqual(quote["chargeable"], Decimal(expected))
        for ldm, expected in [("1.999", 0), ("2", 1000), ("2.999", 1000), ("3", 1200), ("3.2", 1200)]:
            self.assertEqual(Shipment(area=Decimal(ldm) * Decimal("2.4")).ldm_minimum(), expected)
        for piece in [Piece("Europalette", 1, 1, None, 80, 100),
                      Piece("Europalette", 1, 1, 120, None, 100),
                      Piece("Europalette", 1, 1, 120, 80, 0),
                      Piece("Einwegpalette", 1, 1, 250.01, 80, 100)]:
            with self.assertRaises(TariffInputError):
                measure_shipment([piece])

    def test_inbound_fixed_freight_and_separate_failed_pickup_invoice(self):
        shipment = measure_shipment([Piece("Europalette", 1, 900, 190, 60, 160)])
        contracted = calculate_quote(shipment, 559, 24.5, fixed_freight=290, fees=["Abholavis"])
        self.assertEqual(contracted["diesel_fee"], Decimal("71.05"))
        self.assertEqual(contracted["total"], Decimal("373.05"))
        self.assertEqual(calculate_failed_pickup(24.5)["total"], Decimal("43.58"))
        tariff = calculate_quote(shipment, 559, 24.5, fees=["Abholavis"])
        self.assertEqual(tariff["freight"]["Grundfracht"], Decimal("255.98"))

    def test_invoice_with_historical_diesel_and_current_rate(self):
        shipment = measure_shipment([pallet(92, height=80)])
        historical = calculate_quote(shipment, 554, 19)
        self.assertEqual(historical["freight"]["Grundfracht"], Decimal("96.39"))
        self.assertEqual(historical["total"], Decimal("114.70"))
        self.assertEqual(calculate_quote(shipment, 554, 23.5)["total"], Decimal("119.04"))

    def test_confirmed_freight_and_diesel_terms(self):
        shipment = measure_shipment([Piece("Sonstiger Stellplatz", 1, 346, 166, 240, 68)])
        for rate, expected in [(19, "166.60"), (20, "168.00"), (23.5, "172.90")]:
            quote = calculate_quote(shipment, None, rate, fixed_freight=140)
            self.assertIsNone(quote["km_band"])
            self.assertEqual(quote["total"], Decimal(expected))
        included = calculate_quote(shipment, None, 23.5, fixed_freight=62.46, diesel_included=True)
        self.assertEqual(included["total"], Decimal("62.46"))
        extra = calculate_quote(shipment, None, 20, fixed_freight=140, diesel_included=True, failed_pickup=True)
        self.assertEqual(extra["total"], Decimal("182.00"))

    def test_reference_quote(self):
        result = calculate_quote(measure_shipment([pallet()]), 100, 23.5)
        self.assertEqual((result["km_band"], result["kg_band"]), (100, 200))
        self.assertEqual(result["freight"]["Grundfracht"], Decimal("75.63"))
        self.assertEqual(result["diesel_fee"], Decimal("17.77"))
        self.assertEqual(result["total"], Decimal("93.40"))

    def test_band_edges_and_source_prices(self):
        for km, kg, expected in [(40, 50, "36.57"), (40.01, 50.01, "43.92"),
                                 (700, 900.01, "255.98"), (1100, 4500, "496.04")]:
            pieces = [Piece("Abtragbares Packstück", 1, kg, 30, 25, 10)] if kg < 2000 else [pallet(1500, 3)]
            result = calculate_quote(measure_shipment(pieces), km, 0)
            self.assertEqual(result["total"], Decimal(expected))
        for km, pieces in [(1100.01, [pallet()]), (100, [pallet(1500.01, 3)])]:
            with self.assertRaises(TariffInputError):
                calculate_quote(measure_shipment(pieces), km, 23.5)

    def test_measurements_and_tariff_limits(self):
        half = Piece("Halbpalette", 1, 30, 80, 60, 50)
        self.assertEqual(measure_shipment([half]).basic_weight, 75)
        self.assertEqual(measure_shipment([pallet(height=None)]).basic_weight, 336)
        other = Piece("Sonstiger Stellplatz", 1, 50, 125, 80, 50)
        self.assertEqual(measure_shipment([other]).basic_weight, 400)
        self.assertEqual(measure_shipment([pallet(count=8)]).ldm, Decimal("3.2"))
        for length, width, expected in [(239.9, 200, 0), (240, 200, 1000), (240, 300, None)]:
            piece = Piece("Abtragbares Packstück", 1, 25, length, width, 20)
            if expected is None:
                with self.assertRaises(TariffInputError):
                    measure_shipment([piece])
            else:
                self.assertEqual(measure_shipment([piece]).ldm_minimum(), expected)
        self.assertEqual(measure_shipment([Piece("Sonstiger Stellplatz", 2, 50, 200, 180, 40)]).ldm_minimum(), 1200)
        for pieces, liftgate in [([pallet(1000.1)], True), ([pallet(2000.1)], False),
                                 ([pallet(height=240.01)], False), ([pallet(count=9)], False), ([], False)]:
            with self.assertRaises(TariffInputError):
                measure_shipment(pieces, liftgate)
        self.assertEqual(measure_shipment([pallet(1000, height=240)], True).actual, 1000)

    def test_diesel_base_and_additional_services(self):
        result = calculate_quote(measure_shipment([pallet()]), 100, 23.5, failed_pickup=True,
                                 redelivery=True, fees=["Fahreravis"], euro_exchange=1,
                                 cash_on_delivery=100, insurance_value=49000, appointment="OEC 12 Uhr")
        self.assertEqual(result["freight"]["Erneute Zustellung"], Decimal("56.06"))
        self.assertEqual(result["diesel_fee"], Decimal("39.17"))
        self.assertEqual(result["total"], Decimal("307.16"))
        self.assertEqual(calculate_quote(measure_shipment([pallet(401)]), 100, 0,
                                        appointment="OEC 10 Uhr")["extras"]["OEC 10 Uhr"], 120)
        for extra in [dict(insurance_value=50000), dict(euro_exchange=2), dict(cage_exchange=1)]:
            with self.assertRaises(TariffInputError):
                calculate_quote(measure_shipment([pallet()]), 100, 23.5, **extra)
        with self.assertRaises(TariffInputError):
            calculate_quote(measure_shipment([pallet(1300, 2)]), 100, 23.5, appointment="Next Day bis 16 Uhr")


if __name__ == "__main__":
    unittest.main()
