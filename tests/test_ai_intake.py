"""不访问外部服务，验证模型输出的来源、单位、错误处理与 DeepSeek HTTP 契约。"""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from forge import ai_intake as ai, intake


TEXT = "安装底板，长度二十厘米，宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2。"


def item(name="length", value=20, unit="cm", evidence="长度二十厘米"):
    return {"name": name, "value": value, "unit": unit, "evidence": evidence}


def payload(*fields):
    return {"part": "plate", "fields": list(fields)}


class AIIntakeTests(unittest.TestCase):
    def setUp(self):
        self.config = ai.Config("deepseek", "unit-test-key", "deepseek-flash")

    def test_configs_are_server_only_and_ignore_removed_provider(self):
        configs = ai.load_configs({"ai": {"deepseek": {"api_key": "saved"},
                                         "openai": {"api_key": "unused", "model": "unused"}}},
                                  {"OPENAI_API_KEY": "unrelated", "DRAWINGFORGE_OPENAI_API_KEY": "unused"})
        self.assertEqual(set(configs), {"deepseek"})
        self.assertTrue(configs["deepseek"].ready)
        self.assertFalse(ai.load_configs({}, {"OPENAI_API_KEY": "unrelated"})["deepseek"].ready)

    def test_explicit_environment_and_secrets_configs(self):
        configs = ai.load_configs({"ai": {"deepseek": {"api_key": "saved", "model": "saved-model"}}},
                                  {"DRAWINGFORGE_DEEPSEEK_API_KEY": "override", "DRAWINGFORGE_DEEPSEEK_MODEL": "override-model"})
        self.assertTrue(configs["deepseek"].ready)
        self.assertEqual(configs["deepseek"].api_key, "override")
        self.assertEqual(configs["deepseek"].model, "override-model")

    def test_complete_candidates_create_valid_plate_spec(self):
        data = payload(item(), item("width", 120, "mm", "宽度120毫米"),
                       item("thickness", 6, "mm", "板厚6毫米"), item("hole_d", 8, "mm", "孔径8毫米"),
                       item("margin", 15, "mm", "孔心距边15毫米"),
                       item("material", "Q235B", "", "Q235B"), item("qty", 2, "", "数量2"))
        candidates = ai.validate_candidates(data, TEXT, self.config)
        self.assertEqual(intake.missing(candidates), [])
        self.assertEqual(candidates["length"].value, 200)
        self.assertEqual(candidates["length"].raw, "长度二十厘米")
        self.assertIn("DeepSeek", candidates["length"].extractor)
        self.assertEqual(intake.to_spec(candidates)["holes"][0], {"x": -85, "y": -45, "d": 8})

    def test_removed_provider_cannot_send_requests(self):
        with patch("urllib.request.urlopen") as request:
            with self.assertRaisesRegex(ai.AIError, "当前仅支持 DeepSeek"):
                ai.parse_message(TEXT, ai.Config("openai", "unused", "unused"))
            request.assert_not_called()

    def test_fabricated_evidence_and_values_are_rejected(self):
        for data in (payload(item(evidence="长度20厘米")), payload(item(value=200)),
                     payload(item("material", "304", "", "Q235B")), payload(item(value=True))):
            with self.subTest(data=data), self.assertRaises(ai.AIError):
                ai.validate_candidates(data, TEXT, self.config)

    def test_missing_units_cannot_be_filled_by_model(self):
        candidates = ai.validate_candidates(payload(item(value=200, unit="mm", evidence="长度200")),
                                             "安装底板，长度200", self.config)
        self.assertEqual(candidates["length"].status, "unit_missing")
        self.assertIsNone(candidates["length"].value)
        with self.assertRaises(intake.IntakeError):
            intake.to_spec(candidates)

    def test_model_unit_spellings_are_normalised(self):
        """模型常把单位写成「毫米/MM/millimeter」，不能因此整段作废。"""
        text = "安装底板，长200mm、宽120mm、厚6mm，孔径8mm，孔心距边20mm，材料Q235B，数量2件"
        data = payload({"name": "length", "value": 200, "unit": "毫米", "evidence": "长200mm"},
                       {"name": "width", "value": 120, "unit": "MM", "evidence": "宽120mm"},
                       {"name": "thickness", "value": "6", "unit": "millimeter", "evidence": "厚6mm"},
                       {"name": "hole_d", "value": 8, "unit": "", "evidence": "孔径8mm"},
                       {"name": "margin", "value": 20, "unit": "mm", "evidence": "孔心距边20mm"},
                       {"name": "material", "value": "Q235B", "unit": "", "evidence": "材料Q235B"},
                       {"name": "qty", "value": 2, "unit": "", "evidence": "数量2件"})
        candidates = ai.validate_candidates(data, text, self.config)
        self.assertEqual(intake.missing(candidates), [])
        self.assertEqual(candidates["thickness"].value, 6)
        self.assertEqual(candidates["hole_d"].value, 8)

    def test_explicit_global_unit_and_inconsistent_unit(self):
        candidates = ai.validate_candidates(payload(item(value=200, unit="mm", evidence="长度200")),
                                             "单位为毫米，长度200", self.config)
        self.assertEqual(candidates["length"].value, 200)
        with self.assertRaises(ai.AIError):
            ai.validate_candidates(payload(item(unit="mm")), TEXT, self.config)

    def test_unknown_duplicate_and_extra_fields_are_rejected(self):
        for data in (payload(item("price")), payload(item(), item()),
                     {**payload(item()), "run_code": "anything"}):
            with self.subTest(data=data), self.assertRaises(ai.AIError):
                ai.validate_candidates(data, TEXT, self.config)

    def test_invalid_quantities_and_negative_evidence_are_rejected(self):
        for data, text in [(payload(item("qty", 1.5, "", "数量1.5")), "数量1.5"),
                           (payload(item("qty", 1000, "", "数量1000")), "数量1000"),
                           (payload(item(value=20, unit="mm", evidence="长度-20毫米")), "长度-20毫米")]:
            with self.subTest(data=data), self.assertRaises(ai.AIError):
                ai.validate_candidates(data, text, self.config)

    def test_unconfigured_and_unsupported_inputs_do_not_call_api(self):
        with patch("urllib.request.urlopen") as request:
            with self.assertRaises(ai.AIError):
                ai.parse_message(TEXT, ai.Config("deepseek"))
            for text in ("带沉孔的安装底板", "法兰，外径160毫米", "板长100毫米，表面处理发黑", "底板，六个通孔", "底板孔数6"):
                with self.assertRaises(intake.UnsupportedError):
                    ai.parse_message(text, self.config)
            request.assert_not_called()

    def test_deepseek_request_contract(self):
        content = json.dumps(payload(item()), ensure_ascii=False)
        data = {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                "usage": {"total_tokens": 12}}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as request:
            result = ai.parse_message(TEXT, self.config)
        self.assertEqual(result.candidates["length"].value, 200)
        self.assertEqual(result.usage, {"total_tokens": 12})
        self.assertEqual(result.cost["status"], "unavailable")
        request.assert_called_once()
        sent = request.call_args.args[0]
        self.assertEqual(sent.full_url, ai.ENDPOINTS["deepseek"])
        self.assertEqual(sent.get_header("Authorization"), "Bearer unit-test-key")
        body = json.loads(sent.data)
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertEqual(body["messages"][1]["content"], TEXT)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(body["thinking"], {"type": "disabled"})

    def test_errors_do_not_expose_credentials_or_retry(self):
        error = HTTPError(ai.ENDPOINTS["deepseek"], 401, "unit-test-key", {}, io.BytesIO(b"unit-test-key"))
        with patch("urllib.request.urlopen", side_effect=error) as request:
            with self.assertRaises(ai.AIError) as caught:
                ai.parse_message(TEXT, self.config)
            self.assertNotIn("unit-test-key", str(caught.exception))
            request.assert_called_once()
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(ai.AIError):
                ai.parse_message(TEXT, self.config)

    def test_blank_truncated_and_non_json_outputs_are_rejected(self):
        for content, finish in [(" ", "stop"), ("{}", "length"), ("not json", "stop")]:
            data = {"choices": [{"finish_reason": finish, "message": {"content": content}}]}
            with self.subTest(content=content), patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())):
                with self.assertRaises(ai.AIError):
                    ai.parse_message(TEXT, self.config)


if __name__ == "__main__":
    unittest.main()
