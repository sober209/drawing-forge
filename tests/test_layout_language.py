"""Natural layout language must not create phantom unhandled requirements."""
import unittest

from forge import workbench as wb


FULL = "请生成一块矩形安装底板，长200毫米、宽120毫米、板厚6毫米，四角各一个直径8毫米的等径通孔，每个孔心到相邻两边均为15毫米，材料Q235B，数量2件。"
EQUAL = "是的四角各一个等径通孔，且每个孔心到相邻两边的距离相同"


class LayoutLanguageTests(unittest.TestCase):
    def ready(self):
        state = wb.new_workspace()
        wb.submit(state, FULL)
        return state

    def test_exact_demo_sentence_ready_without_model(self):
        state = self.ready()
        self.assertEqual(wb.blockers(state), [])
        self.assertEqual(state["draft"]["margin"].value, 15)
        self.assertEqual(state["draft"]["hole_d"].value, 8)
        wb.make_confirmation(state)

    def test_equal_edge_confirmation_not_unhandled(self):
        state = self.ready()
        wb.submit(state, EQUAL, pending=["每个孔心到相邻两边的距离相同"])
        self.assertEqual(wb.blockers(state), [])

    def test_old_value_conflicts_until_explicit_revision(self):
        state = wb.new_workspace()
        wb.submit(state, "孔心距边20mm")
        wb.submit(state, FULL)
        self.assertIn("margin", state["conflicts"])
        wb.submit(state, "孔心距边改为15毫米")
        self.assertNotIn("margin", state["conflicts"])
        self.assertEqual(wb.blockers(state), [])

    def test_unequal_and_mixed_unknown_requirements_remain_blocking(self):
        for text in ("每个孔心到相邻两边的距离不相同",
                     "每个孔心到相邻两边分别15毫米和20毫米",
                     "每个孔心到相邻两边的距离相同并增加切口"):
            with self.subTest(text=text):
                state = self.ready()
                wb.submit(state, text, pending=[text])
                self.assertTrue(wb.blockers(state))

    def test_equal_confirmation_never_drops_slot(self):
        state = self.ready()
        wb.submit(state, "还要两条长槽")
        wb.submit(state, EQUAL)
        self.assertTrue(any(i["status"] == "open" and "长槽" in i["evidence"] for i in state["issues"]))

    def test_old_false_alarm_recovers_with_audited_event(self):
        state = self.ready()
        wb._issue(state, "尚未明确如何落实，请补充或明确撤回：请生成四角各等径通孔每个", FULL, "T1")
        wb._issue(state, "尚未明确如何落实，请补充或明确撤回：且每个孔心到相邻两边距离相同", EQUAL, "T1")
        wb.submit(state, "孔心距边改为15毫米")
        self.assertEqual(wb.blockers(state), [])
        self.assertTrue(all(i["status"] == "resolved" for i in state["issues"]))
        self.assertEqual(sum(e["action"] == "supported_requirement_resolved" for e in state["events"]), 2)
