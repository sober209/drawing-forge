"""使用模拟模型响应验证提交、人工确认和页面重跑；不产生真实 API 费用。"""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from forge import ai_intake as ai
from forge.ai_cost import estimate_cost
from forge import intake
from ui.ai_review import confirmation_markup

APP = Path(__file__).resolve().parents[1] / "app.py"
TEXT = "安装底板，长度200毫米，宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2"


def candidates():
    fields = [("length", 200, "mm", "长度200毫米"), ("width", 120, "mm", "宽度120毫米"),
              ("thickness", 6, "mm", "板厚6毫米"), ("hole_d", 8, "mm", "孔径8毫米"),
              ("margin", 15, "mm", "孔心距边15毫米"), ("material", "Q235B", "", "Q235B"),
              ("qty", 2, "", "数量2")]
    return ai.validate_candidates({"part": "plate", "fields": [dict(name=n, value=v, unit=u, evidence=e) for n, v, u, e in fields]},
                                   TEXT, ai.Config("deepseek", "unit-test-key", "deepseek-flash"))


class AIUITests(unittest.TestCase):
    def test_only_explicit_submission_calls_model_and_confirmation_generates(self):
        configs = {"deepseek": ai.Config("deepseek", "unit-test-key", "deepseek-flash")}
        usage = {"prompt_tokens": 400, "completion_tokens": 117, "total_tokens": 517, "prompt_cache_hit_tokens": 100}
        result = ai.Result(candidates(), "deepseek", "deepseek-flash", usage, estimate_cost("deepseek", "deepseek-flash", usage))
        with patch("ui.ai_settings.configs", return_value=configs), patch("forge.ai_intake.parse_message", return_value=result) as model:
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            self.assertEqual(list(app.exception), [])
            model.assert_not_called()
            self.assertEqual(app.selectbox(key="intake_engine").options, ["DeepSeek AI", "规则识别"])
            self.assertFalse(any("OpenAI" in widget.value for widget in app.caption))
            next(widget for widget in app.text_input if widget.label == "底板需求").input(TEXT)
            next(button for button in app.button if button.label == "发送").click().run()
            self.assertEqual(model.call_count, 1)
            self.assertIsNone(app.session_state["chat_run"])
            self.assertEqual(app.session_state["draft"]["length"].value, 200)
            self.assertTrue(any("本次估算费用：¥0.00077–0.00154 元（人民币）" in widget.value for widget in app.markdown))
            app.radio(key="ui_appearance").set_value("深色").run()
            self.assertEqual(model.call_count, 1)
            next(button for button in app.button if button.label == "确认参数并生成验收").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.session_state["chat_run"]["summary"]["硬性错误"], 0)
            self.assertEqual(model.call_count, 1)

    def test_stale_provider_selection_migrates_to_rule_mode(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai.Config("deepseek")}), patch("forge.ai_intake.parse_message") as model:
            app = AppTest.from_file(str(APP), default_timeout=20)
            app.session_state["intake_engine"] = "OpenAI AI"
            app.session_state["ai_usage"] = {"服务": "OpenAI", "模型": "old-model"}
            app.run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.selectbox(key="intake_engine").value, "规则识别")
            self.assertIsNone(app.session_state["ai_usage"])
            next(widget for widget in app.text_input if widget.label == "底板需求").input(TEXT)
            next(button for button in app.button if button.label == "发送").click().run()
            self.assertEqual(app.session_state["draft"]["length"].value, 200)
            model.assert_not_called()

    def test_confirmation_uses_wrapped_raw_evidence_and_escapes_markup(self):
        draft = candidates()
        draft["length"].raw = '长度200毫米<script>alert("x")</script>'
        markup = confirmation_markup(draft)
        self.assertIn("&lt;script&gt;", markup)
        self.assertNotIn("<script>", markup)
        self.assertNotIn("DeepSeek", markup)
        self.assertIn("原文依据", markup)
        self.assertIn("DeepSeek", intake.source_digest(draft))

    def test_unit_completion_keeps_extraction_provenance(self):
        draft = {"length": intake.Cand(raw="长20", source="对话", status="unit_missing", extractor="DeepSeek / test-model")}
        intake.apply_unit_statement(draft, "单位都是厘米")
        self.assertEqual(draft["length"].value, 200)
        self.assertEqual(draft["length"].extractor, "DeepSeek / test-model")

    def test_timeout_preserves_previous_draft_and_does_not_generate(self):
        configs = {"deepseek": ai.Config("deepseek", "unit-test-key", "deepseek-flash")}
        with patch("ui.ai_settings.configs", return_value=configs), patch("forge.ai_intake.parse_message", side_effect=ai.AIError("请求超时")) as model:
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            app.session_state["draft"] = {"length": candidates()["length"]}
            next(widget for widget in app.text_input if widget.label == "底板需求").input("宽度120毫米")
            next(button for button in app.button if button.label == "发送").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.session_state["draft"]["length"].value, 200)
            self.assertNotIn("width", app.session_state["draft"])
            self.assertIsNone(app.session_state["chat_run"])
            model.assert_called_once()


if __name__ == "__main__":
    unittest.main()
