"""New two-entry app and confirmation flow, without live model calls."""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from forge import ai_intake as ai, intake
from forge.vision import VisionConfig
from ui.ai_review import confirmation_markup

APP = Path(__file__).resolve().parents[1] / "app.py"


class AIUITests(unittest.TestCase):
    def test_manual_parameter_change_requires_new_confirmation(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai.Config("deepseek")}):
            app=AppTest.from_file(str(APP),default_timeout=30).run()
            app.radio(key="generation_mode").set_value("手动填写").run()
            app.checkbox(key="manual_confirm").check().run()
            next(w for w in app.number_input if w.label=="外径（mm）").set_value(170).run()
            self.assertFalse(app.checkbox(key="manual_confirm").value)
            self.assertTrue(next(b for b in app.button if b.label=="确认并生成").disabled)
    def test_two_entries_and_manual_confirmation(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai.Config("deepseek")}):
            app = AppTest.from_file(str(APP), default_timeout=30).run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual([tab.label for tab in app.tabs], ["出图", "验图"])
            app.radio(key="generation_mode").set_value("手动填写").run()
            self.assertEqual(list(app.exception), [])
            self.assertTrue(next(button for button in app.button if button.label == "确认并生成").disabled)
            app.checkbox(key="manual_confirm").check().run()
            next(button for button in app.button if button.label == "确认并生成").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.session_state["run"]["summary"]["硬性错误"], 0)

    def test_photo_without_server_config_has_manual_fallback(self):
        with (patch("ui.ai_settings.configs", return_value={"deepseek": ai.Config("deepseek")}),
              patch("ui.photo._config", return_value=VisionConfig(api_key="", base_url="", model=""))):
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            app.radio(key="model_source").set_value("照片生成").run()
            self.assertEqual(list(app.exception), [])
            self.assertTrue(any("单视图" in message.value for message in app.info))
            app.button(key="photo_manual_unconfigured").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.radio(key="generation_mode").value, "手动填写")

    def test_confirmation_escapes_markup_and_keeps_provenance(self):
        draft = {"length": intake.Cand(value=200, unit="mm", raw='长度200毫米<script>alert("x")</script>',
                                       source="对话", extractor="DeepSeek / test-model")}
        markup = confirmation_markup(draft)
        self.assertIn("&lt;script&gt;", markup)
        self.assertNotIn("<script>", markup)
        self.assertIn("DeepSeek", intake.source_digest(draft))
        draft = {"length": intake.Cand(raw="长20", source="对话", status="unit_missing",
                                       extractor="DeepSeek / test-model")}
        intake.apply_unit_statement(draft, "单位都是厘米")
        self.assertEqual(draft["length"].value, 200)
        self.assertEqual(draft["length"].extractor, "DeepSeek / test-model")


if __name__ == "__main__":
    unittest.main()
