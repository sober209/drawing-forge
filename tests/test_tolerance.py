import unittest

from forge.tolerance import linear_tolerance, describe


class ToleranceTests(unittest.TestCase):
    def test_anchor_values(self):
        self.assertEqual(linear_tolerance("m", 20), 0.2)
        self.assertEqual(linear_tolerance("m", 60), 0.3)

    def test_order_within_segment(self):
        # 精密 f < 中等 m < 粗糙 c < 最粗 v（20mm 落在 >6~30 段）
        vals = [linear_tolerance(g, 20) for g in "fmcv"]
        self.assertEqual(vals, [0.1, 0.2, 0.5, 1.0])

    def test_anchor_values_full_table(self):
        # 与 GB/T 1804-2000 表 1 逐点核对（抽查各段）
        self.assertEqual(linear_tolerance("m", 1), 0.1)
        self.assertEqual(linear_tolerance("f", 5), 0.05)
        self.assertEqual(linear_tolerance("c", 20), 0.5)
        self.assertEqual(linear_tolerance("v", 100), 1.5)
        self.assertEqual(linear_tolerance("m", 500), 0.8)
        self.assertEqual(linear_tolerance("c", 1500), 3.0)
        self.assertEqual(linear_tolerance("v", 2500), 8.0)
        self.assertIsNone(linear_tolerance("f", 2500))   # f 在 >2000~4000 段无规定
        self.assertIsNone(linear_tolerance("v", 1))      # v 在 0.5~3 段无规定

    def test_boundary_is_lower_segment(self):
        self.assertEqual(linear_tolerance("m", 30), 0.2)
        self.assertEqual(linear_tolerance("m", 30.0001), 0.3)

    def test_missing_grade_falls_back(self):
        self.assertIsNone(linear_tolerance(None, 20))
        self.assertIn("默认", describe(None, 20))

    def test_v_05_3_has_no_value(self):
        self.assertIsNone(linear_tolerance("v", 1))


if __name__ == "__main__":
    unittest.main()


