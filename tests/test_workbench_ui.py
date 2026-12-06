"""Real app workflow, including a real DXF build and independent readback."""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from forge import ai_intake, intake, workbench
from forge.conversation_ai import TurnResult

APP = Path(__file__).resolve().parents[1] / "app.py"
COMPLETE = "矩形安装底板，四角各一个等径通孔，长度200毫米，宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2"


class WorkbenchUITests(unittest.TestCase):
    def app(self):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertEqual(list(app.exception), [])
        return app

    def send(self, app, text):
        app.text_area(key="wb_text").input(text)
        app.button(key="FormSubmitter:wb_message-发送到工作台").click().run()
        self.assertEqual(list(app.exception), [])

    def confirm(self, app):
        rev = app.session_state["workbench"]["revision"]
        app.checkbox(key=f"wb_confirm_{rev}").check().run()
        app.button(key="wb_generate").click().run()
        self.assertEqual(list(app.exception), [])

    def test_conversation_confirmation_readback_and_stale_result(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai_intake.Config("deepseek")}):
            app = self.app()
            self.assertEqual(app.radio(key="generation_mode").value, "模型出图")
            self.assertEqual(app.radio(key="model_source").value, "描述生成")
            self.send(app, "矩形安装底板，四角各一个等径通孔，长度200毫米")
            self.assertTrue(app.button(key="wb_generate").disabled)
            self.send(app, "宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2")
            self.assertEqual(workbench.blockers(app.session_state["workbench"]), [])
            self.assertEqual(app.session_state["workbench"]["versions"], [])
            self.confirm(app)
            version = app.session_state["workbench"]["versions"][0]
            self.assertEqual(version["result"]["summary"]["硬性错误"], 0)
            self.assertEqual(len(version["result"]["manifest"]["holes"]), 4)
            old_width = version["confirmation"]["spec"]["width"]
            self.send(app, "宽度改为130毫米")
            self.assertTrue(any("已过期" in x.value for x in app.warning))
            self.assertEqual(app.session_state["workbench"]["versions"][0]["confirmation"]["spec"]["width"], old_width)

    def test_conflicts_and_slots_cannot_silently_generate(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai_intake.Config("deepseek")}):
            app = self.app()
            self.send(app, COMPLETE)
            self.send(app, "宽度130毫米，还需要两条长槽")
            state = app.session_state["workbench"]
            self.assertIn("width", state["conflicts"])
            self.assertTrue(any("长槽" in i["evidence"] for i in state["issues"] if i["status"] == "open"))
            self.assertTrue(app.button(key="wb_generate").disabled)
            self.assertEqual(state["versions"], [])

    def test_timeout_keeps_draft_but_blocks_generation_and_no_rerun_requests(self):
        config = {"deepseek": ai_intake.Config("deepseek", "test-key", "test-model")}
        with patch("ui.ai_settings.configs", return_value=config), patch("forge.conversation_ai.parse_turn", side_effect=ai_intake.AIError("请求超时")) as call:
            app = self.app()
            state = workbench.new_workspace()
            workbench.submit(state, COMPLETE)
            app.session_state["workbench"] = state
            self.send(app, "宽度改为130毫米")
            state = app.session_state["workbench"]
            self.assertEqual(state["draft"]["width"].value, 120)
            self.assertTrue(workbench.blockers(state))
            self.assertEqual(call.call_count, 1)
            app.radio(key="ui_appearance").set_value("深色").run()
            self.assertEqual(call.call_count, 1)
            self.assertTrue(app.button(key="wb_generate").disabled)

    def test_failed_build_does_not_create_completed_version(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai_intake.Config("deepseek")}):
            app = self.app()
            self.send(app, COMPLETE)
            with patch("forge.render.build", side_effect=OSError("test")):
                self.confirm(app)
            self.assertEqual(app.session_state["workbench"]["versions"], [])
            self.assertTrue(any("未保存新版本" in x.value for x in app.error))

    def test_settings_sidebar_contains_controls_without_usage_instructions(self):
        with patch("ui.ai_settings.configs", return_value={"deepseek": ai_intake.Config("deepseek")}):
            app = self.app()
            self.assertTrue(any(x.label == "外观模式" for x in app.radio))
            self.assertTrue(any(x.label == "主题色" for x in app.selectbox))
            self.assertFalse(any("调整外观" in x.value or "本次会话中保留" in x.value for x in app.caption))
            self.assertFalse(any(x.label == "会话与保存说明" for x in app.expander))


if __name__ == "__main__":
    unittest.main()
