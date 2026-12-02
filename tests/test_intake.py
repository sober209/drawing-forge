"""对话/参数表入口的回归测试（对应 codex 给的 7 条验收标准）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from forge import intake  # noqa: E402
from forge.schema import Manifest  # noqa: E402

FULL = ("安装底板，长20厘米、宽12厘米、厚6毫米，"
        "四角通孔直径8毫米，孔心距边15毫米，Q235B，数量2")


class IntakeTest(unittest.TestCase):
    def test_1_full_sentence_gives_200x120x6(self):
        c = intake.parse_plate_message(FULL)
        self.assertEqual(intake.missing(c), [])
        spec = intake.to_spec(c)
        self.assertEqual((spec["length"], spec["width"], spec["thickness"]), (200.0, 120.0, 6.0))
        # 孔心距边 → 四角孔的确定性坐标
        self.assertEqual(len(spec["holes"]), 4)
        self.assertEqual(spec["holes"][0], {"x": -85.0, "y": -45.0, "d": 8.0})

    def test_2_missing_thickness_blocks(self):
        c = intake.parse_plate_message("安装底板，长200、宽120，孔Ø8，孔心距边15，Q235B，数量2")
        self.assertIn("thickness", intake.missing(c))
        with self.assertRaises(intake.IntakeError):
            intake.to_spec(c)

    def test_2b_unit_missing_is_not_assumed(self):
        c = intake.parse_plate_message("安装底板，长200、宽120、厚6，孔Ø8，孔心距边15，Q235B，数量2")
        self.assertEqual(c["length"].status, "unit_missing")
        self.assertIn("length", intake.missing(c))

    def test_3_conflict_blocks_until_chosen(self):
        c = intake.parse_plate_message(FULL)
        draft, conf, _revs = intake.merge(dict(c), intake.parse_plate_csv(
            b"length,width,thickness,hole_d,margin,material,qty,units\n200,120,8,8,15,Q235B,2,mm\n"))
        self.assertEqual(conf, ["thickness"])
        self.assertEqual(draft["thickness"].status, "conflict")
        self.assertIn("thickness", intake.missing(draft))
        opts = intake.conflict_options(draft["thickness"])
        self.assertEqual(len(opts), 2)
        fixed = intake.resolve_conflict(draft["thickness"], 1)
        self.assertEqual(fixed.value, 8.0)

    def test_3b_same_source_is_revision_not_conflict(self):
        c = intake.parse_plate_message(FULL)
        d, conf, revs = intake.merge(dict(c), intake.parse_plate_message(
            "安装底板，长20厘米、宽12厘米、厚6毫米，四角通孔直径8毫米，孔心距边15毫米，Q235B，数量4"))
        self.assertEqual(conf, [])          # 同一来源后说的算改口，不是冲突
        self.assertEqual([r[0] for r in revs], ["qty"])
        self.assertEqual(d["qty"].value, 4)

    def test_4_cylinder_is_rejected_not_downgraded(self):
        with self.assertRaises(intake.UnsupportedError):
            intake.parse_plate_message("带中心孔的圆柱体，外径60，高100，中心通孔直径20")

    def test_5_csv_matches_conversation(self):
        c = intake.parse_plate_csv(
            b"length,width,thickness,hole_d,margin,material,qty,units\n20,12,6,8,15,Q235B,2,cm\n")
        self.assertEqual(c["length"].value, 200.0)   # cm → mm
        self.assertEqual(c["qty"].value, 2)

    def test_6_change_invalidates_confirmation(self):
        c = intake.parse_plate_message(FULL)
        s1 = intake.to_spec(c)
        c2 = dict(c)
        c2["thickness"] = intake.Cand(value=8.0, unit="mm", raw="8 毫米", source="对话")
        s2 = intake.to_spec(c2)
        self.assertNotEqual(s1, s2)

    def test_7_spec_builds_valid_manifest(self):
        m = Manifest.from_dict(intake.to_spec(intake.parse_plate_message(FULL)))
        self.assertEqual(m.part, "plate")
        self.assertEqual(len(m.holes), 4)

    def test_8_hole_outside_sheet_is_refused(self):
        c = intake.parse_plate_message("安装底板，长200、宽120、厚6毫米，四角通孔直径60毫米，孔心距边15毫米，Q235B，数量2")
        with self.assertRaises(intake.IntakeError):
            intake.to_spec(c)   # 距边 15 < 半径 30 → 孔出界


if __name__ == "__main__":
    unittest.main()
