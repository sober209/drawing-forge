"""Decision, batch and signable report behavior."""
from datetime import date
import re
import unittest

from forge.delivery import decision, batch_rows, batch_csv
from forge.oqa import Check
from forge.pdf_report import build_pdf


class Facts:
    tol_grade = ""


class DeliveryTests(unittest.TestCase):
    def test_three_decision_states(self):
        self.assertEqual(decision([]).verdict, "本次检查通过")
        self.assertEqual(decision([Check("孔数", "6", "5", False)]).verdict, "本次检查未通过")
        self.assertEqual(decision(missing="验收依据").verdict, "需补证据（缺 验收依据）")
        self.assertTrue(decision([Check("标注缺失", "应有", "未找到", False, "soft")]).verdict.startswith("需补证据"))

    def test_top_three_deviation_order_is_stable(self):
        checks = [Check("A", "Ø160", "Ø159.0", False),
                  Check("B", "Ø160", "Ø150.0", False),
                  Check("C", "Ø160", "Ø155.0", False),
                  Check("D", "Ø160", "Ø155.0", False)]
        issues = decision(checks, Facts()).issues
        self.assertEqual([item.split("：")[0] for item in issues], ["B", "C", "D"])
        self.assertIn("超差 20.0 倍", issues[0])

    def test_batch_summary_counts_and_csv(self):
        results = [{"filename": "one.dxf", "decision": decision([Check("孔数", "6", "5", False)]),
                    "hard_count": 1, "warning_count": 2, "elapsed": 1.234},
                   {"filename": "two.dxf", "decision": decision(),
                    "hard_count": 0, "warning_count": 0, "elapsed": .1}]
        rows = batch_rows(results)
        self.assertEqual((rows[0]["硬性错误数"], rows[0]["提示数"]), (1, 2))
        self.assertEqual(rows[1]["结论"], "需补证据（缺 验收依据）")
        self.assertIn("one.dxf", batch_csv(results).decode("utf-8-sig"))

    def test_pdf_is_nonempty_with_number_and_verdict(self):
        pdf = build_pdf(number="DF-20261206-001", filename="one.dxf", dxf_bytes=b"DXF",
                        verdict="本次检查未通过", checks=[Check("外径", "Ø160", "Ø150", False)],
                        report_date=date(2026, 12, 6))
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 3000)
        self.assertEqual(len(re.findall(rb"/Type /Page\b", pdf)), 1)
        raw_title = re.search(rb"/Title \((.*?)\) /Trapped", pdf).group(1)
        title = re.sub(rb"\\([0-7]{3})", lambda match: bytes([int(match.group(1), 8)]), raw_title).decode("utf-16")
        self.assertIn("DF-20261206-001", title)
        self.assertIn("本次检查未通过", title)


if __name__ == "__main__":
    unittest.main()
