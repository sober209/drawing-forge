import unittest

from forge.tolerance import linear_tolerance, describe


class ToleranceTests(unittest.TestCase):
    def test_anchor_values(self):
        self.assertEqual(linear_tolerance("m", 20), 0.2)
        self.assertEqual(linear_tolerance("m", 60), 0.3)

    def test_order_within_segment(self):
        vals = [linear_tolerance(g, 20) for g in "mfcv"]
        self.assertEqual(vals, sorted(vals))
        self.assertTrue(vals[3] > vals[2] > vals[1] > vals[0])

    def test_boundary_is_lower_segment(self):
        self.assertEqual(linear_tolerance("m", 30), 0.2)
        self.assertEqual(linear_tolerance("m", 30.0001), 0.3)

    def test_missing_grade_falls_back(self):
        self.assertIsNone(linear_tolerance(None, 20))
        self.assertIn("default", describe(None, 20))

    def test_v_05_3_has_no_value(self):
        self.assertIsNone(linear_tolerance("v", 1))


if __name__ == "__main__":
    unittest.main()


