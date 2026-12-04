import tempfile
import unittest
from pathlib import Path

import ezdxf

from forge.extract import extract, bom, _parse_title_block
from forge import general


EXTERNAL = Path(r"C:\Users\ASUS\Desktop\面试\示例图纸.dxf")


class ExternalReadingTests(unittest.TestCase):
    def test_interview_assembly_is_level_one_with_seven_bom_rows(self):
        if not EXTERNAL.exists():
            self.skipTest(f"外部示例图不在本机：{EXTERNAL}")
        facts = extract(EXTERNAL)
        rows = bom(facts, EXTERNAL)
        self.assertEqual(facts.insunits, 6)
        self.assertEqual(facts.unit_name, "米")
        self.assertEqual(facts.read_level, 1)
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0]["零件编号"], "P-1001")
        self.assertIn("P-3001", {row["零件编号"] for row in rows})
        self.assertEqual(len(facts.hole_circles()), 0)
        self.assertEqual(facts.title["零件名称"], "副仪表板总成")
        self.assertEqual(facts.title["图号"], "KZL-2026-0042")
        checks = general.inspect(EXTERNAL)
        self.assertEqual(sum(1 for check in checks if not check.ok and check.severity == "hard"), 0)
        self.assertEqual(sum(1 for check in checks if not check.ok and check.name == "标题栏字段"), 1)

    def test_unknown_units_do_not_default_to_millimetres(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "unknown-units.dxf"
            doc = ezdxf.new("R2010")
            doc.header["$INSUNITS"] = 0
            model = doc.modelspace()
            model.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True,
                                 dxfattribs={"layer": "轮廓"})
            model.add_circle((20, 20), 4, dxfattribs={"layer": "轮廓"})
            doc.saveas(path)
            facts = extract(path)
            self.assertEqual(facts.unit_name, "未知")
            self.assertEqual(facts.read_level, 0)
            self.assertEqual(facts.hole_circles(), [])

    def test_block_attributes_and_localized_title_are_read(self):
        texts = [{"content": "产品：组件", "layer": "图框", "x": 1, "y": 1},
                 {"content": "图号：A-01", "layer": "图框", "x": 2, "y": 1}]
        title = _parse_title_block(texts)
        self.assertEqual(title, {"零件名称": "组件", "图号": "A-01"})


if __name__ == "__main__":
    unittest.main()
