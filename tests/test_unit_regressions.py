"""Offline regressions for dimensionless fields and ambiguous unit evidence."""
import unittest

from forge import ai_intake as ai, intake, workbench as wb


class UnitRegressionTests(unittest.TestCase):
    config = ai.Config("deepseek", "unused", "test")

    def candidate(self, name, value, unit, evidence, text=None):
        return ai.validate_candidates({"part": "unknown", "fields": [
            dict(name=name, value=value, unit=unit, evidence=evidence)]}, text or evidence, self.config)[name]

    def test_global_unit_never_converts_quantity_or_material(self):
        state = wb.new_workspace()
        wb.submit(state, "2件", candidates={"qty": intake.Cand(raw="2件", status="unit_missing")})
        wb.submit(state, "单位都是厘米")
        self.assertIsNone(state["draft"]["qty"].value)
        self.assertEqual(state["draft"]["qty"].status, "unit_missing")
        draft = {"qty": intake.Cand(raw="2件", status="unit_missing"),
                 "material": intake.Cand(raw="Q235B", status="unit_missing"),
                 "length": intake.Cand(raw="长20", status="unit_missing")}
        self.assertEqual(intake.apply_unit_statement(draft, "单位都是厘米"), ["length"])
        self.assertIsNone(draft["qty"].value)
        self.assertIsNone(draft["material"].value)
        self.assertEqual(draft["length"].value, 200)

    def test_qty_piece_aliases_and_wide_quotation(self):
        for unit in ("", "件", "pcs", "pieces"):
            with self.subTest(unit=unit):
                c = self.candidate("qty", 2, unit, "长200mm，2件")
                self.assertEqual((c.value, c.unit, c.status), (2, "", "ok"))
        c = self.candidate("material", "Q235B", "", "长200mm，材料Q235B")
        self.assertEqual(c.value, "Q235B")
        for unit in ("cm", "mm", "inch"):
            with self.subTest(unit=unit), self.assertRaises(ai.AIError):
                self.candidate("qty", 2, unit, "2件")

    def test_identical_explicit_quote_does_not_conflict_with_missing_unit(self):
        for quote, expected in (("长200mm", 200), ("长20cm", 200)):
            state = wb.new_workspace()
            wb.submit(state, quote, candidates={"length": intake.Cand(raw=quote, status="unit_missing")})
            self.assertNotIn("length", state["conflicts"])
            self.assertEqual(state["draft"]["length"].value, expected)

    def test_distinct_values_still_conflict(self):
        state = wb.new_workspace()
        wb.submit(state, "长200mm，长210mm")
        self.assertEqual(len(state["conflicts"]["length"]), 2)

    def test_thread_spec_is_never_metres_or_plain_hole(self):
        for spec in ("M8", "M 8", "M 10"):
            self.assertEqual(ai._norm_unit("", spec), "")
            with self.subTest(spec=spec), self.assertRaises(intake.UnsupportedError):
                self.candidate("hole_d", 8 if "8" in spec else 10, "mm", spec)
        self.assertEqual(self.candidate("length", 2, "m", "长2m").value, 2000)

    def test_unsupported_units_remain_visible_and_block_global_refill(self):
        for model_unit in ("inch", "mm", ""):
            state = wb.new_workspace()
            c = self.candidate("length", 200, model_unit, "长200inch")
            self.assertEqual(c.status, "unit_unknown")
            self.assertEqual(c.unit, "inch")
            wb.submit(state, "长200inch", candidates={"length": c})
            wb.submit(state, "单位都是mm")
            self.assertNotEqual(state["draft"]["length"].status, "ok")
            self.assertTrue(wb.blockers(state))
            row = intake.confirm_rows({"length": c})[0]
            self.assertIn("暂不支持", row["状态"])
        draft = intake.parse_plate_message("底板长200inch")
        self.assertEqual(intake.apply_unit_statement(draft, "单位都是mm"), [])

    def test_numeric_answer_with_length_unit_cannot_answer_qty(self):
        state = wb.new_workspace()
        state["asked"] = "qty"
        wb.submit(state, "2cm")
        self.assertNotIn("qty", state["draft"])
        self.assertTrue(state["issues"])

    def test_unit_mismatch_and_fabricated_values_still_rejected(self):
        for value, unit in ((20, "mm"), (200, "cm")):
            with self.subTest(value=value), self.assertRaises(ai.AIError):
                self.candidate("length", value, unit, "长20cm")


if __name__ == "__main__":
    unittest.main()
