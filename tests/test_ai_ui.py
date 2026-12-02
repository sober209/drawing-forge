"""使用模拟模型响应验证提交、人工确认和页面重跑；不产生真实 API 费用。"""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from forge import ai_intake as ai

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
        configs = {"deepseek": ai.Config("deepseek", "unit-test-key", "deepseek-flash"), "openai": ai.Config("openai")}
        result = ai.Result(candidates(), "deepseek", "deepseek-flash", {"total_tokens": 25})
        with patch("ui.ai_settings.configs", return_value=configs), patch("forge.ai_intake.parse_message", return_value=result) as model:
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            self.assertEqual(list(app.exception), [])
            model.assert_not_called()
            next(widget for widget in app.text_input if widget.label == "底板需求").input(TEXT)
            next(button for button in app.button if button.label == "发送").click().run()
            self.assertEqual(model.call_count, 1)
            self.assertIsNone(app.session_state["chat_run"])
            self.assertEqual(app.session_state["draft"]["length"].value, 200)
            app.radio(key="ui_appearance").set_value("深色").run()
            self.assertEqual(model.call_count, 1)
            next(button for button in app.button if button.label == "确认参数并生成验收").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.session_state["chat_run"]["summary"]["硬性错误"], 0)
            self.assertEqual(model.call_count, 1)

    def test_timeout_preserves_previous_draft_and_does_not_generate(self):
        configs = {"deepseek": ai.Config("deepseek", "unit-test-key", "deepseek-flash"), "openai": ai.Config("openai")}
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
