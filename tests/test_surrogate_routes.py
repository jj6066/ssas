import unittest

from ssas_api.surrogate_routes import METRIC_CODES, _histogram, _percentile


class SurrogateSafetyRouteTest(unittest.TestCase):
    def test_all_eight_surrogate_safety_metrics_are_available_in_display_order(self):
        self.assertEqual(
            METRIC_CODES,
            ("TTC", "PET", "PPET", "TGAP", "SGAP", "DRAC", "MDRAC", "BR"),
        )

    def test_percentile_interpolates_values(self):
        self.assertEqual(_percentile([0.0, 1.0, 2.0], 0.5), 1.0)
        self.assertEqual(_percentile([], 0.5), None)

    def test_histogram_preserves_single_value_population(self):
        self.assertEqual(
            _histogram([0.5, 0.5]),
            [{"lower": 0.5, "upper": 0.5, "count": 2}],
        )


if __name__ == "__main__":
    unittest.main()
