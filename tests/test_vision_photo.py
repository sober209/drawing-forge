import io
import json
import unittest
from unittest.mock import patch

from PIL import Image

from forge import photo_cad, vision
from ui.photo import _empty_geometry_message


SHAPE = {"outline": [[.1, .1], [.9, .1], [.9, .7], [.1, .7]],
         "holes": [{"x": .25, "y": .25, "r": .025}]}


class _Response:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _limit):
        return self.data


class VisionPhotoTests(unittest.TestCase):
    def setUp(self):
        self.config = vision.VisionConfig("test-key", "https://example.test/v1", "vision-test")

    def test_preprocess_and_calibrated_round_trip(self):
        image = io.BytesIO()
        Image.new("RGB", (200, 120), "white").save(image, "PNG")
        processed = vision.preprocess(image.getvalue())
        self.assertTrue(processed.startswith(b"\x89PNG"))
        shape = photo_cad.calibrate(SHAPE, 0, 1, 160)
        result = photo_cad.generate_and_check(shape)
        self.assertEqual(result["status"], "本次检查全部通过")
        self.assertTrue(all(ok for _, ok in result["checks"]))
        self.assertIn("未覆盖", result["report"])
        landscape = photo_cad.calibrate(SHAPE, 0, 1, 160, image_ratio=.5)
        self.assertAlmostEqual(landscape["outline"][2][1], -60)

    def test_empty_timeout_and_embedded_error_are_human_readable(self):
        for payload in (b"", b'{"error":{"message":"internal"}}', b'{"choices":[{"message":{"content":""}}]}'):
            with self.subTest(payload=payload), patch("urllib.request.urlopen", return_value=_Response(payload)):
                with self.assertRaises(vision.VisionError) as caught:
                    vision.recognize(b"png", self.config)
                self.assertIn("手动填写", str(caught.exception))
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaisesRegex(vision.VisionError, "超时"):
                vision.recognize(b"png", self.config)

    def test_valid_response_and_invalid_coordinates(self):
        payload = {"choices": [{"message": {"content": json.dumps(SHAPE)}}]}
        with patch("urllib.request.urlopen", return_value=_Response(json.dumps(payload).encode())):
            self.assertEqual(vision.recognize(b"png", self.config), SHAPE)
        with self.assertRaises(vision.VisionError):
            vision.validate_geometry({"outline": [[0, 0], [2, 0], [0, 1]], "holes": []})

    def test_empty_geometry_distinguishes_multiple_views(self):
        empty = {"choices": [{"message": {"content": "{}"}}]}
        count = {"choices": [{"message": {"content": "3"}}]}
        responses = [_Response(json.dumps(item).encode()) for item in (empty, count)]
        with patch("urllib.request.urlopen", side_effect=responses) as request:
            with self.assertRaises(vision.EmptyGeometryError) as caught:
                vision.recognize(b"png", self.config)
            message = _empty_geometry_message(b"png", self.config, str(caught.exception))
        self.assertIn("请只截取其中一个视图再上传", message)
        self.assertIn("截图工具", message)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.kwargs["timeout"], 8)

    def test_empty_geometry_view_check_degrades(self):
        fallback = "模型未返回可用的轮廓和孔，请改用手动填写。"
        for response in ("1", "无法判断"):
            with self.subTest(response=response):
                envelope = {"choices": [{"message": {"content": response}}]}
                with patch("urllib.request.urlopen", return_value=_Response(json.dumps(envelope).encode())):
                    self.assertEqual(_empty_geometry_message(b"png", self.config, fallback), fallback)
        for failure in (TimeoutError(), OSError("offline")):
            with self.subTest(failure=failure), patch("urllib.request.urlopen", side_effect=failure):
                self.assertEqual(_empty_geometry_message(b"png", self.config, fallback), fallback)
        with patch("urllib.request.urlopen", return_value=_Response(b'{"error":{"message":"internal"}}')):
            self.assertEqual(_empty_geometry_message(b"png", self.config, fallback), fallback)

    def test_successful_recognition_makes_one_request(self):
        payload = {"choices": [{"message": {"content": json.dumps(SHAPE)}}]}
        with patch("urllib.request.urlopen", return_value=_Response(json.dumps(payload).encode())) as request:
            self.assertEqual(vision.recognize(b"png", self.config), SHAPE)
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
