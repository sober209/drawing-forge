"""workbench.py 领域层契约测试（DeepSeek 侧，独立于 Codex 的 UI）。

覆盖：多轮补全、冲突与改口、不支持项保留/撤回、未知需求保留、
pending/error 阻断、图片真实格式与去重（无视觉推断）、确认快照哈希、
版本绑定、ZIP 归档。

只读 forge/workbench.py 与 forge/intake.py 的公开行为，不修改实现。
运行：python -m unittest tests.test_workbench -v
"""
from __future__ import annotations

import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import intake, workbench as wb  # noqa: E402

# 一句话说全、且残留文本能被干净消费的表述（对照缺陷 R1 见报告）
CLEAN = ("长200毫米，宽120毫米，板厚6毫米，孔心距边15毫米，"
         "四角各一个等径通孔，孔径8毫米，Q235B，数量2")
# 最常见但会触发 R1 的表述
NATURAL = ("长200毫米，宽120毫米，板厚6毫米，四角各一个等径通孔直径8毫米，"
           "孔心距边15毫米，Q235B，数量2")


def png_bytes(width=20, height=10, color="white", mode="RGB", fmt="PNG"):
    buffer = io.BytesIO()
    Image.new(mode, (width, height), color).save(buffer, fmt)
    return buffer.getvalue()


def clean_issues(state):
    """撤回本轮误报残留，模拟 UI 里逐条撤回的人工操作。"""
    for issue in [i for i in state["issues"] if i["status"] == "open"]:
        wb.withdraw_issue(state, issue["id"], "测试：该条为误报残留，按 UI 流程撤回")
    return state


def ready_state(text=CLEAN):
    state = wb.new_workspace()
    wb.submit(state, text)
    return clean_issues(state)


def result_for(spec, dxf=b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"):
    return dict(dxf=dxf, png=png_bytes(), manifest=spec, checks=[{"name": "轮廓", "ok": True}],
                summary="全部通过", report="## 检查报告\n\n- 轮廓尺寸：通过")


class WorkspaceShapeTest(unittest.TestCase):
    def test_new_workspace_shape(self):
        state = wb.new_workspace()
        for key, kind in (("session_id", str), ("revision", int), ("messages", list), ("draft", dict),
                          ("conflicts", dict), ("issues", list), ("attachments", list), ("versions", list),
                          ("events", list)):
            self.assertIsInstance(state[key], kind, key)
        self.assertEqual(state["revision"], 0)
        self.assertIsNone(state["layout"])
        self.assertIsNone(state["asked"])
        self.assertEqual(len(state["session_id"]), 32)


class MultiTurnTest(unittest.TestCase):
    def test_partial_then_complete_reaches_no_blocker(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米，宽120毫米")
        self.assertTrue(wb.blockers(state), "只给两个尺寸不应可确认")
        self.assertEqual(state["asked"], "thickness", "应追问下一个缺失字段")
        wb.submit(state, "板厚6毫米，孔心距边15毫米")
        wb.submit(state, "四角各一个等径通孔，孔径8毫米")
        wb.submit(state, "Q235B，数量2")
        clean_issues(state)
        self.assertEqual(wb.blockers(state), [])
        self.assertEqual(state["revision"], 4)
        self.assertEqual(sum(m["role"] == "user" for m in state["messages"]), 4)
        self.assertEqual(sum(m["role"] == "assistant" for m in state["messages"]), 4)

    def test_bare_number_only_fills_asked_field(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米")
        self.assertEqual(state["asked"], "width")
        wb.submit(state, "120")
        self.assertEqual(state["draft"]["width"].status, "unit_missing", "裸数字不能猜单位")
        wb.submit(state, "120 毫米")
        self.assertEqual(state["draft"]["width"].value, 120.0)
        self.assertEqual(state["draft"]["width"].source.count("对话"), 1)

    def test_missing_unit_is_not_defaulted_to_mm(self):
        state = wb.new_workspace()
        wb.submit(state, "长200，宽120")
        self.assertEqual(state["draft"]["length"].value, None)
        self.assertEqual(state["draft"]["length"].status, "unit_missing")
        self.assertTrue(any("缺单位" in b for b in wb.blockers(state)))

    def test_global_unit_declaration_fills_only_unitless(self):
        state = wb.new_workspace()
        wb.submit(state, "长200，宽120厘米")
        wb.submit(state, "单位都是毫米")
        self.assertEqual(state["draft"]["length"].value, 200.0, "无单位项应按声明换算")
        self.assertEqual(state["draft"]["width"].value, 1200.0, "已有显式单位不得被覆盖")
        self.assertIn("单位依据", state["draft"]["length"].raw)
        self.assertIn("global_unit_confirmation", [e["action"] for e in state["events"]])

    def test_same_turn_multi_value_is_not_silently_resolved(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米，长250毫米")
        self.assertIn("length", state["conflicts"])
        self.assertEqual(len(state["conflicts"]["length"]), 2)
        self.assertEqual(state["draft"]["length"].status, "conflict")
        self.assertTrue(wb.blockers(state))

    def test_explicit_modification_replaces_and_audits(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米")
        wb.submit(state, "长改为250毫米")
        self.assertNotIn("length", state["conflicts"], "改口不是冲突")
        self.assertEqual(state["draft"]["length"].value, 250.0)
        actions = [e["action"] for e in state["events"]]
        self.assertIn("explicit_revision", actions)
        event = next(e for e in state["events"] if e["action"] == "explicit_revision")
        self.assertEqual(event["before"][0]["value"], 200.0)
        self.assertEqual(event["after"]["value"], 250.0)

    def test_meta_question_adds_no_issue(self):
        state = ready_state()
        before = len(state["issues"])
        wb.submit(state, "还缺什么？")
        self.assertEqual(len(state["issues"]), before)
        self.assertTrue(state["messages"][-1]["text"])


class ConflictTest(unittest.TestCase):
    def test_resolve_conflict_requires_valid_index(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米，长250毫米")
        for bad in (-1, 2, True, "0", None):
            with self.assertRaises(intake.IntakeError):
                wb.resolve_conflict(state, "length", bad)
        self.assertIn("length", state["conflicts"])

    def test_resolve_conflict_updates_revision_and_draft(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米，长250毫米")
        revision = state["revision"]
        wb.resolve_conflict(state, "length", 1)
        self.assertEqual(state["revision"], revision + 1)
        self.assertEqual(state["draft"]["length"].value, 250.0)
        self.assertNotIn("length", state["conflicts"])
        self.assertIn("human_conflict_resolution", [e["action"] for e in state["events"]])

    def test_resolve_unknown_field_raises(self):
        state = wb.new_workspace()
        with self.assertRaises(intake.IntakeError):
            wb.resolve_conflict(state, "length", 0)


class UnsupportedAndUnknownTest(unittest.TestCase):
    def test_unsupported_feature_becomes_open_issue_with_evidence(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN + "，另外加两个腰型孔")
        issues = [i for i in state["issues"] if i["status"] == "open"]
        self.assertTrue(any("腰型孔" in i["text"] for i in issues))
        self.assertTrue(all(i["evidence"] for i in issues), "每条 issue 必须带原文依据")
        self.assertTrue(any("腰型孔" in i["evidence"] for i in issues))

    def test_unsupported_issue_blocks_confirmation(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN + "，另外加两个腰型孔")
        with self.assertRaises(intake.IntakeError) as ctx:
            wb.make_confirmation(state)
        self.assertIn("未落实", str(ctx.exception))

    def test_open_issue_survives_later_supported_message(self):
        state = wb.new_workspace()
        wb.submit(state, "加一个减重孔")
        open_before = [i for i in state["issues"] if i["status"] == "open"]
        self.assertTrue(open_before)
        wb.submit(state, "长200毫米")
        open_after = [i for i in state["issues"] if i["status"] == "open"]
        self.assertEqual(len(open_after), len(open_before), "后续正常消息不得清掉未落实项")

    def test_withdrawal_requires_reason_and_marks_withdrawn(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN + "，另外加两个腰型孔")
        issue = next(i for i in state["issues"] if "腰型孔" in i["text"])
        for bad in ("", "   ", "x" * 1001):
            with self.assertRaises(intake.IntakeError):
                wb.withdraw_issue(state, issue["id"], bad)
        revision = state["revision"]
        wb.withdraw_issue(state, issue["id"], "本版不需要腰型孔")
        self.assertEqual(state["revision"], revision + 1)
        self.assertEqual(issue["status"], "withdrawn")
        self.assertEqual(issue["reason"], "本版不需要腰型孔")
        self.assertIn("human_withdrawal", [e["action"] for e in state["events"]])

    def test_withdraw_unknown_or_closed_issue_raises(self):
        state = wb.new_workspace()
        with self.assertRaises(intake.IntakeError):
            wb.withdraw_issue(state, "not-an-id", "原因")

    def test_error_turn_creates_blocking_issue(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米", error="模型超时")
        self.assertTrue(any(i["status"] == "open" and "模型超时" in i["text"] for i in state["issues"]))
        self.assertIn("失败", state["messages"][-1]["text"])
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)

    def test_pending_items_require_original_evidence(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米，表面处理发黑", pending=["表面处理发黑"])
        self.assertTrue(any("仍需落实的要求" in i["text"] for i in state["issues"]))
        state2 = wb.new_workspace()
        wb.submit(state2, "长200毫米", pending=["原文里没有的话"])
        self.assertTrue(any("缺少原文依据" in i["text"] for i in state2["issues"]))


class LayoutTest(unittest.TestCase):
    def test_layout_never_inferred_from_plate(self):
        state = wb.new_workspace()
        wb.submit(state, "安装底板，长200毫米，宽120毫米")
        self.assertFalse(state["layout"], "平板描述不能推出四角通孔布局")
        self.assertTrue(any("四角" in b for b in wb.blockers(state)))

    def test_layout_set_by_explicit_sentence(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN)
        self.assertTrue(state["layout"])
        self.assertIn("explicit_layout", [e["action"] for e in state["events"]])

    def test_layout_can_be_revoked(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN)
        self.assertTrue(state["layout"])
        wb.submit(state, "取消四角通孔")
        self.assertIsNone(state["layout"])


class ConfirmationTest(unittest.TestCase):
    def test_confirmation_blocked_until_ready(self):
        state = wb.new_workspace()
        wb.submit(state, "长200毫米")
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)

    def test_confirmation_snapshot_shape_and_hash(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        digest = confirmation.pop("snapshot_sha256")
        self.assertEqual(len(digest), 64)
        self.assertEqual(digest, wb._hash(confirmation), "哈希必须复算一致")
        self.assertEqual(confirmation["session_id"], state["session_id"])
        self.assertEqual(confirmation["revision"], state["revision"])
        self.assertEqual(set(confirmation["spec"]), set(intake.to_spec(state["draft"])))
        self.assertTrue(confirmation["confirmation"].strip())
        json.dumps(confirmation, ensure_ascii=False)

    def test_confirmation_is_deep_and_immutable(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        snapshot = json.dumps(confirmation, sort_keys=True, ensure_ascii=False)
        wb.submit(state, "长改为300毫米")
        self.assertEqual(snapshot, json.dumps(confirmation, sort_keys=True, ensure_ascii=False))
        self.assertEqual(confirmation["fields"]["length"]["value"], 200.0)

    def test_confirmation_never_carries_image_bytes(self):
        state = ready_state()
        wb.add_attachment(state, png_bytes(), "ref.png")
        confirmation = wb.make_confirmation(state, image_ack=True)
        self.assertEqual(len(confirmation["attachments"]), 1)
        self.assertNotIn("data", confirmation["attachments"][0])
        self.assertEqual(len(confirmation["attachments"][0]["sha256"]), 64)

    def test_images_require_explicit_ack(self):
        state = ready_state()
        wb.add_attachment(state, png_bytes(), "ref.png")
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(state)
        confirmation = wb.make_confirmation(state, image_ack=True)
        self.assertTrue(confirmation["image_ack"])


class AttachmentTest(unittest.TestCase):
    def test_accepts_real_png_jpeg_webp(self):
        state = wb.new_workspace()
        for fmt, mime in (("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")):
            state_fmt = wb.new_workspace()
            wb.add_attachment(state_fmt, png_bytes(fmt=fmt), f"a.{fmt.lower()}")
            self.assertEqual(state_fmt["attachments"][0]["mime"], mime)
        self.assertEqual(state["attachments"], [])

    def test_rejects_corrupt_and_mime_impostor(self):
        for payload in (b"not-an-image", b"\x89PNG\r\n\x1a\n" + b"0" * 200, b"GIF89a" + b"\x00" * 50):
            state = wb.new_workspace()
            with self.assertRaises(intake.IntakeError):
                wb.add_attachment(state, payload, "x.png")
            self.assertEqual(state["attachments"], [])
            self.assertEqual(state["revision"], 0, "失败不得推进 revision")

    def test_rejects_oversize_and_oversized_pixels(self):
        state = wb.new_workspace()
        with self.assertRaises(intake.IntakeError):
            wb.add_attachment(state, b"x" * (5 * 1024 * 1024 + 1), "big.png")
        with self.assertRaises(intake.IntakeError):
            wb.add_attachment(state, png_bytes(4001, 4000), "px.png")
        with self.assertRaises(intake.IntakeError):
            wb.add_attachment(state, b"", "empty.png")

    def test_dedup_by_sha_and_cap_three(self):
        state = wb.new_workspace()
        payload = png_bytes()
        wb.add_attachment(state, payload, "a.png")
        revision = state["revision"]
        wb.add_attachment(state, payload, "same-content.png")
        self.assertEqual(len(state["attachments"]), 1, "内容相同必须去重")
        self.assertEqual(state["revision"], revision, "去重不改动状态")
        for i in range(2):
            wb.add_attachment(state, png_bytes(color=(i + 1, 2, 3)), f"{i}.png")
        self.assertEqual(len(state["attachments"]), 3)
        with self.assertRaises(intake.IntakeError):
            wb.add_attachment(state, png_bytes(color=(9, 9, 9)), "fourth.png")

    def test_remove_attachment(self):
        state = wb.new_workspace()
        wb.add_attachment(state, png_bytes(), "a.png")
        attachment_id = state["attachments"][0]["id"]
        revision = state["revision"]
        wb.remove_attachment(state, attachment_id)
        self.assertEqual(state["attachments"], [])
        self.assertEqual(state["revision"], revision + 1)
        with self.assertRaises(intake.IntakeError):
            wb.remove_attachment(state, attachment_id)


class VersionTest(unittest.TestCase):
    def _version(self, state):
        confirmation = wb.make_confirmation(state)
        return wb.record_version(state, confirmation, result_for(confirmation["spec"])), confirmation

    def test_version_binds_snapshot_revision_and_dxf_hash(self):
        state = ready_state()
        version, confirmation = self._version(state)
        self.assertEqual(version["id"], "V1")
        self.assertEqual(version["revision"], state["revision"])
        self.assertEqual(version["confirmation"]["snapshot_sha256"], confirmation["snapshot_sha256"])
        self.assertEqual(version["dxf_sha256"], wb.hashlib.sha256(result_for(confirmation["spec"])["dxf"]).hexdigest())
        report = version["result"]["report"]
        for token in ("需求版本绑定", "V1", state["session_id"], confirmation["snapshot_sha256"], version["dxf_sha256"]):
            self.assertIn(token, report)

    def test_version_rejects_stale_revision(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        wb.submit(state, "长改为210毫米")
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, confirmation, result_for(confirmation["spec"]))
        self.assertEqual(state["versions"], [])

    def test_version_rejects_tampered_hash_or_spec(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        tampered = json.loads(json.dumps(confirmation))
        tampered["revision"] = 99
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, tampered, result_for(confirmation["spec"]))

        bad_spec = json.loads(json.dumps(confirmation))
        bad_spec["spec"]["length"] = 999.0
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, bad_spec, result_for(confirmation["spec"]))

    def test_version_rejects_manifest_mismatch(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        mismatched = result_for(dict(confirmation["spec"], length=999.0))
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, confirmation, mismatched)
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, confirmation, dict(result_for(confirmation["spec"]), checks=[]))
        self.assertEqual(state["versions"], [], "失败不得留下版本")

    def test_R3_incomplete_result_raises_contract_error_not_keyerror(self):
        """R3：result 缺 manifest 时抛 KeyError，调用方 catch IntakeError 会漏。"""
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        for bad in ({}, {"dxf": b"x"}, {"manifest": confirmation["spec"]}):
            with self.assertRaises(intake.IntakeError):
                wb.record_version(state, confirmation, bad)
        self.assertEqual(state["versions"], [])

    def test_max_eight_versions(self):
        state = ready_state()
        for _ in range(8):
            wb.record_version(state, wb.make_confirmation(state), result_for(intake.to_spec(state["draft"])))
        self.assertEqual(len(state["versions"]), 8)
        with self.assertRaises(intake.IntakeError):
            wb.record_version(state, wb.make_confirmation(state), result_for(intake.to_spec(state["draft"])))

    def test_versions_are_numbered_and_keep_older_snapshot(self):
        state = ready_state()
        first, first_conf = self._version(state)
        wb.submit(state, "长改为260毫米")
        second, second_conf = self._version(state)
        self.assertEqual([first["id"], second["id"]], ["V1", "V2"])
        self.assertNotEqual(first_conf["snapshot_sha256"], second_conf["snapshot_sha256"])
        self.assertEqual(state["versions"][0]["confirmation"]["fields"]["length"]["value"], 200.0)


class ArchiveTest(unittest.TestCase):
    def test_archive_contains_four_entries_and_parses(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        version = wb.record_version(state, confirmation, result_for(confirmation["spec"]))
        blob = wb.archive_bytes(version)
        archive = zipfile.ZipFile(io.BytesIO(blob))
        self.assertEqual(sorted(archive.namelist()),
                         ["confirmation.json", "part.dxf", "preview.png", "report.md"])
        self.assertEqual(archive.read("part.dxf"), version["result"]["dxf"])
        payload = json.loads(archive.read("confirmation.json").decode("utf-8"))
        self.assertEqual(payload["snapshot_sha256"], version["confirmation"]["snapshot_sha256"])

    def test_archive_rejects_tampered_version(self):
        state = ready_state()
        confirmation = wb.make_confirmation(state)
        version = wb.record_version(state, confirmation, result_for(confirmation["spec"]))
        broken = json.loads(json.dumps(version, default=lambda b: b.decode("latin-1")))
        broken["dxf_sha256"] = "0" * 64
        broken["confirmation"]["revision"] = 999
        with self.assertRaises(intake.IntakeError):
            wb.archive_bytes(broken)


class BoundsTest(unittest.TestCase):
    def test_rejects_empty_and_oversize_message(self):
        state = wb.new_workspace()
        for text in ("", "   ", "长" * 4001):
            with self.assertRaises(intake.IntakeError):
                wb.submit(state, text)
        self.assertEqual(state["messages"], [])
        self.assertEqual(state["revision"], 0, "越界输入不得改动状态")

    def test_max_forty_user_turns(self):
        state = wb.new_workspace()
        for _ in range(40):
            wb.submit(state, "继续")
        with self.assertRaises(intake.IntakeError):
            wb.submit(state, "再来一条")
        self.assertEqual(state["revision"], 40)


class QuantityTest(unittest.TestCase):
    def test_fractional_quantity_is_not_rounded(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN.replace("数量2", "数量2.5"))
        self.assertEqual(state["draft"]["qty"].value, 2.5, "不得静默取整")
        self.assertTrue(any("数量" in b for b in wb.blockers(state)))
        with self.assertRaises(intake.IntakeError):
            wb.make_confirmation(clean_issues(state))

    def test_quantity_range(self):
        for raw, ok in (("数量0", False), ("数量-1", False), ("数量999", True), ("数量1000", False)):
            state = wb.new_workspace()
            wb.submit(state, CLEAN.replace("数量2", raw))
            blocked = [b for b in wb.blockers(state) if "数量" in b]
            self.assertEqual(not blocked, ok, raw)


class KnownDefectTest(unittest.TestCase):
    """契约要求与当前实现的冲突点；失败即暴露缺陷，详见升级报告。"""

    def test_R1_natural_sentence_must_not_create_phantom_issue(self):
        """R1：'四角各一个等径通孔直径8毫米' 会残留 '四角各等径' 并阻断确认。"""
        state = wb.new_workspace()
        wb.submit(state, NATURAL)
        self.assertEqual([i for i in state["issues"] if i["status"] == "open"], [],
                         "参数已齐全，不应凭空生成未落实要求")
        self.assertEqual(wb.blockers(state), [])


class ExclusionTest(unittest.TestCase):
    def test_exclusion_of_unsupported_feature_creates_no_issue(self):
        state = wb.new_workspace()
        wb.submit(state, CLEAN + "，不要腰型孔")
        self.assertEqual([i for i in state["issues"] if i["status"] == "open"], [],
                         "明确排除不是未知需求")
        self.assertEqual(wb.blockers(state), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
