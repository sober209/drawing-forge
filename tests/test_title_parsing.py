import unittest

from forge.extract import _parse_title_block
from forge.oqa import _title
from forge.extract import Facts


class TitleParsingTests(unittest.TestCase):
    def test_inline_title_labels_and_product_alias_are_read(self):
        texts = [
            {"content": "产品：副仪表板总成", "layer": "图框", "x": 251, "y": 50},
            {"content": "图号：KZL-2026-0042", "layer": "图框", "x": 303, "y": 50},
            {"content": "材料：Q235B", "layer": "图框", "x": 303, "y": 35},
            {"content": "日期：2026-11-16", "layer": "图框", "x": 355, "y": 35},
            {"content": "单位：mm", "layer": "图框", "x": 251, "y": 18},
        ]
        title = _parse_title_block(texts)
        self.assertEqual(title["零件名称"], "副仪表板总成")
        self.assertEqual(title["图号"], "KZL-2026-0042")
        self.assertEqual(title["材料"], "Q235B")
        self.assertEqual(title["单位"], "mm")

    def test_oqa_uses_same_title_parser(self):
        facts = Facts(texts=[{"content": "产品：副仪表板总成", "layer": "图框", "x": 1, "y": 1}])
        self.assertEqual(_title(facts), {"零件名称": "副仪表板总成"})


if __name__ == "__main__":
    unittest.main()
