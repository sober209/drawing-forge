"""Independent safety assertions for the UI/domain integration contract."""
import hashlib
import io
import json
import unittest
import zipfile

from PIL import Image

from forge import intake, workbench as wb
from forge.schema import Manifest

FULL = "矩形安装底板，四角各一个等径通孔，长度200毫米，宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2"


def ready():
    state = wb.new_workspace()
    wb.submit(state, FULL)
    return state


class WorkbenchBindingTests(unittest.TestCase):
    def test_manual_sheet_edit_changes_revision_and_invalidates_confirmation(self):
        state = ready()
        snapshot = wb.make_confirmation(state)
        old_revision = state["revision"]
        wb.edit_field(state, "width", "130")
        self.assertEqual(state["revision"], old_revision + 1)
        self.assertEqual(state["draft"]["width"].source, "人工填写")
        self.assertEqual(state["draft"]["width"].value, 130)
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, snapshot, {})

    def test_unmentioned_hole_layout_never_defaults(self):
        state = wb.new_workspace()
        wb.submit(state, FULL.replace("四角各一个等径通孔，", ""))
        self.assertIsNone(state["layout"])
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)

    def test_withdrawing_slot_does_not_drop_other_unrecognized_requirements(self):
        state = ready()
        wb.submit(state, "还要两条长槽，以及左侧切口")
        for issue in list(state["issues"]):
            if issue["text"] == "尚不支持的要求：长槽":
                wb.withdraw_issue(state, issue["id"], "本版取消长槽")
        self.assertTrue(any(i["status"] == "open" and "切口" in i["text"] for i in state["issues"]))
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)

    def test_explicit_revision_is_scoped_to_its_field(self):
        state = ready()
        wb.submit(state, "长度改为220毫米，宽度130毫米")
        self.assertEqual(state["draft"]["length"].value, 220)
        self.assertIn("width", state["conflicts"])

    def test_same_turn_conflict_cannot_be_overridden_by_candidate(self):
        state = ready()
        wb.submit(state, "宽度改为130毫米或宽度140毫米",
                  candidates={"width": intake.Cand(130, "mm", "宽度改为130毫米", extractor="DeepSeek / test")})
        self.assertIn("width", state["conflicts"])

    def test_fractional_quantity_and_nonfour_holes_block(self):
        for text in ("数量改为2.5", "孔数6", "六个孔"):
            with self.subTest(text=text):
                state = ready()
                wb.submit(state, text)
                self.assertTrue(wb.blockers(state))

    def test_image_reference_needs_ack_and_corrupt_image_never_attaches(self):
        state = ready()
        rev = state["revision"]
        with self.assertRaises(intake.IntakeError):
            wb.add_attachment(state, b"not an image", "pretend.png")
        self.assertEqual(state["revision"], rev)
        data = io.BytesIO()
        Image.new("RGB", (30, 20), "white").save(data, "PNG")
        wb.add_attachment(state, data.getvalue(), "reference.png")
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)
        snap = wb.make_confirmation(state, image_ack=True)
        self.assertNotIn("data", snap["attachments"][0])
        self.assertEqual(snap["attachments"][0]["sha256"], hashlib.sha256(data.getvalue()).hexdigest())
        count, rev = len(state["attachments"]), state["revision"]
        wb.add_attachment(state, data.getvalue(), "same.png")
        self.assertEqual((len(state["attachments"]), state["revision"]), (count, rev))

    def test_snapshot_cannot_follow_mutating_draft_and_old_confirmation_cannot_record(self):
        state = ready()
        snap = wb.make_confirmation(state)
        wb.submit(state, "宽度改为130毫米")
        self.assertEqual(snap["spec"]["width"], 120)
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, snap, {})

    def test_model_failure_preserves_previous_values_and_blocks(self):
        state = ready()
        wb.submit(state, "宽度改为130毫米", error="timeout")
        self.assertEqual(state["draft"]["width"].value, 120)
        self.assertTrue(wb.blockers(state))

    def test_unit_statement_keeps_original_and_unit_evidence(self):
        state = wb.new_workspace()
        wb.submit(state, "长度20")
        self.assertEqual(state["draft"]["length"].status, "unit_missing")
        wb.submit(state, "单位都是厘米")
        self.assertEqual(state["draft"]["length"].value, 200)
        self.assertIn("长度20", state["draft"]["length"].raw)
        self.assertIn("单位都是厘米", state["draft"]["length"].raw)

    def test_two_unitless_values_cannot_collapse_into_one(self):
        state = wb.new_workspace()
        wb.submit(state, "长度20，长度30")
        self.assertIn("length", state["conflicts"])


if __name__ == "__main__":
    unittest.main()
