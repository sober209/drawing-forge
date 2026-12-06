"""Mock HTTP verifies context, evidence and fail-closed behavior without paid calls."""
import io
import json
import unittest
from unittest.mock import patch

from forge import ai_intake as ai
from forge.conversation_ai import parse_turn


class ConversationAITests(unittest.TestCase):
    config = ai.Config("deepseek", "test-key", "test-model")

    def response(self, fields=None, pending=None, reply="收到，请继续补充宽度。"):
        return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
            {"fields": fields or [], "pending": pending or [], "reply": reply})}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60}}).encode())

    def test_context_and_current_evidence_no_image_or_key_in_messages(self):
        fields = [dict(name="width", value=120, unit="mm", evidence="120毫米")]
        with patch("urllib.request.urlopen", return_value=self.response(fields)) as http:
            result = parse_turn("120毫米", self.config,
                                [{"role": "assistant", "text": "宽度是多少？", "id": "1"}], {}, "width")
        self.assertEqual(result.candidates["width"].value, 120)
        body = json.loads(http.call_args.args[0].data)
        self.assertEqual(body["messages"][-2]["content"], "宽度是多少？")
        self.assertEqual(body["messages"][-1]["content"], "120毫米")
        self.assertNotIn("image_url", str(body))
        self.assertNotIn("test-key", str(body))
        self.assertEqual(body["thinking"], {"type": "disabled"})

    def test_unsupported_retained_as_quote(self):
        with patch("urllib.request.urlopen", return_value=self.response(pending=["两条长槽"])):
            result = parse_turn("还要两条长槽", self.config, [], {})
        self.assertEqual(result.pending, ["两条长槽"])

    def test_invented_or_historical_evidence_rejected(self):
        fields = [dict(name="width", value=120, unit="mm", evidence="宽120毫米")]
        with patch("urllib.request.urlopen", return_value=self.response(fields)):
            with self.assertRaises(ai.AIError):
                parse_turn("就这样", self.config, [{"role": "user", "text": "宽120毫米"}], {})
        with patch("urllib.request.urlopen", return_value=self.response(pending=["凭空的要求"])):
            with self.assertRaises(ai.AIError):
                parse_turn("就这样", self.config, [], {})

    def test_timeout_and_oversize_context_do_not_hide_errors(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaisesRegex(ai.AIError, "超时"):
                parse_turn("长20厘米", self.config, [], {})
        with patch("urllib.request.urlopen") as http:
            with self.assertRaisesRegex(ai.AIError, "未截断历史"):
                parse_turn("继续", self.config, [{"role": "user", "text": "a" * 24000}], {})
            http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
