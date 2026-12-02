"""不访问外部服务，验证模型输出的来源、单位、错误处理与两家 HTTP 契约。"""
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

    def test_configs_are_server_only_and_do_not_reuse_unrelated_credentials(self):
        configs = ai.load_configs({"ai": {"deepseek": {"api_key": "saved"}}},
                                  {"OPENAI_API_KEY": "unrelated", "OPENAI_MODEL": "unrelated"})
        self.assertTrue(configs["deepseek"].ready)
        self.assertFalse(configs["openai"].ready)
        self.assertEqual(configs["openai"].api_key, "")

    def test_explicit_environment_and_secrets_configs(self):
        configs = ai.load_configs({"ai": {"openai": {"api_key": "saved", "model": "test-response-model"}}},
                                  {"DRAWINGFORGE_OPENAI_API_KEY": "override"})
        self.assertTrue(configs["openai"].ready)
        self.assertEqual(configs["openai"].api_key, "override")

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

    def test_openai_base_url_config_and_environment_precedence(self):
        secrets = {"ai": {"openai": {"api_key": "saved", "model": "test-model", "base_url": "https://saved.example/v1"}}}
        self.assertEqual(ai.load_configs(secrets, {})["openai"].base_url, "https://saved.example/v1")
        configs = ai.load_configs(secrets, {"DRAWINGFORGE_OPENAI_BASE_URL": "https://override.example/api/v1",
                                           "OPENAI_BASE_URL": "https://unrelated.example/v1"})
        self.assertEqual(configs["openai"].base_url, "https://override.example/api/v1")
        self.assertEqual(ai.load_configs({}, {"OPENAI_BASE_URL": "https://unrelated.example/v1"})["openai"].base_url, "")
        self.assertEqual(ai._endpoint(configs["deepseek"]), ai.ENDPOINTS["deepseek"])

    def test_openai_custom_base_url_routes_responses_request(self):
        content = json.dumps(payload(item()), ensure_ascii=False)
        data = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}]}
        for base, endpoint in [("", ai.ENDPOINTS["openai"]), ("  ", ai.ENDPOINTS["openai"]),
                               (" https://gateway.example/api/v1/// ", "https://gateway.example/api/v1/responses"),
                               ("http://localhost:8000/v1", "http://localhost:8000/v1/responses")]:
            with self.subTest(base=base), patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as request:
                result = ai.parse_message(TEXT, ai.Config("openai", "unit-test-key", "test-model", base_url=base))
                sent = request.call_args.args[0]
                self.assertEqual(sent.full_url, endpoint)
                self.assertEqual(sent.get_header("Authorization"), "Bearer unit-test-key")
                self.assertEqual(json.loads(sent.data)["input"], TEXT)
                self.assertIs(json.loads(sent.data)["store"], False)
                self.assertEqual(result.candidates["length"].value, 200)
                request.assert_called_once()

    def test_invalid_openai_base_urls_fail_before_network_request(self):
        for base in ("gateway.example/v1", "ftp://gateway.example/v1", "https:///v1", "https://user:secret@gateway.example/v1",
                     "https://gateway.example/v1?key=secret", "https://gateway.example/v1#fragment",
                     "https://gateway.example:bad/v1", "https://gate way.example/v1", "https://gateway.example/\n/v1", 42, None):
            with self.subTest(base=base), patch("urllib.request.urlopen") as request:
                with self.assertRaises(ai.AIError) as caught:
                    ai.parse_message(TEXT, ai.Config("openai", "unit-test-key", "test-model", base_url=base))
                self.assertNotIn("secret", str(caught.exception))
                self.assertNotIn("unit-test-key", str(caught.exception))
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
                ai.parse_message(TEXT, ai.Config("openai"))
            for text in ("带沉孔的安装底板", "法兰，外径160毫米", "板长100毫米，表面处理发黑", "底板，六个通孔", "底板孔数6"):
                with self.assertRaises(intake.UnsupportedError):
                    ai.parse_message(text, self.config)
            request.assert_not_called()

    def test_deepseek_and_openai_request_contracts(self):
        for provider in ("deepseek", "openai"):
            with self.subTest(provider=provider):
                content = json.dumps(payload(item()), ensure_ascii=False)
                data = ({"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                         "usage": {"total_tokens": 12}} if provider == "deepseek" else
                        {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}],
                         "usage": {"total_tokens": 12}})
                with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as request:
                    result = ai.parse_message(TEXT, ai.Config(provider, "unit-test-key", "test-model"))
                self.assertEqual(result.candidates["length"].value, 200)
                self.assertEqual(result.usage, {"total_tokens": 12})
                self.assertEqual(result.cost["status"], "unavailable")
                request.assert_called_once()
                sent = request.call_args.args[0]
                self.assertEqual(sent.full_url, ai.ENDPOINTS[provider])
                self.assertEqual(sent.get_header("Authorization"), "Bearer unit-test-key")
                body = json.loads(sent.data)
                if provider == "openai":
                    self.assertIs(body["store"], False)
                    self.assertEqual(body["input"], TEXT)
                else:
                    self.assertEqual(body["messages"][1]["content"], TEXT)
                    self.assertEqual(body["thinking"], {"type": "disabled"})

    def test_errors_do_not_expose_credentials_or_retry_other_provider(self):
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
