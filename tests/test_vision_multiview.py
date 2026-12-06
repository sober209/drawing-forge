"""Injected vision service only: no paid calls or dependence on local secrets."""
import io
import json
import unittest
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

from forge import vision, photo_cad


SHAPE = {"outline": [[.1, .1], [.9, .1], [.9, .8], [.1, .8]], "holes": []}
BOXES = [[0, 0, .48, .5], [.52, 0, 1, .5]]


class Response(io.BytesIO):
    def __init__(self, content):
        super().__init__(json.dumps({"choices": [{"message": {"content": content}}]}).encode())


class VisionFixture:
    def setUp(self):
        self.config = vision.VisionConfig("fake-key", "https://vision.invalid/v1", "fake-vision")
        output = io.BytesIO()
        Image.new("RGB", (400, 200), "white").save(output, "PNG")
        self.png = output.getvalue()



class MultiViewTests(VisionFixture, unittest.TestCase):
    def test_out_of_bounds_boxes_are_discarded(self):
        self.assertEqual(vision.validate_view_boxes({"views": [[0, 0, .1, .2]]}), [])
        boxes = vision.validate_view_boxes({"views": [[-.1, 0, .5, .5], [0, 0, 1.1, 1],
            [0, 0, True, 1], [0, 0, float("nan"), 1], [.5, 0, .2, 1], [0, 0, .1, .2], BOXES[0]]})
        self.assertEqual(boxes, [BOXES[0]])

    def test_overlapping_boxes_keep_the_larger(self):
        self.assertEqual(vision.validate_view_boxes({"views": [[.1, .1, .8, .8], [0, 0, .9, .9],
                                                              [.92, 0, 1, .9]]}),
                         [[0, 0, .9, .9], [.92, 0, 1, .9]])

    def test_more_than_four_keeps_four_largest(self):
        boxes = [[i*.2, 0, (i+1)*.2, .2+i*.1] for i in range(5)]
        result = vision.validate_view_boxes({"views": boxes})
        self.assertEqual(result, list(reversed(boxes))[0:4])

    def responses(self, *crops):
        return [Response("{}"), Response("3"), Response(json.dumps({"views": BOXES})),
                *[Response(json.dumps(crop)) if isinstance(crop, dict) else crop for crop in crops]]

    def test_one_failed_view_does_not_affect_others(self):
        responses = self.responses(TimeoutError(), SHAPE)
        with patch("urllib.request.urlopen", side_effect=responses) as request:
            result = vision.recognize_views(self.png, self.config)
        self.assertEqual(request.call_count, 5)
        self.assertEqual(result["error"], "")
        self.assertIsNone(result["views"][0]["geometry"])
        self.assertEqual(result["views"][0]["error"], "该视图识别失败")
        self.assertEqual(result["views"][1]["geometry"], SHAPE)
        with Image.open(io.BytesIO(result["views"][1]["png"])) as crop:
            self.assertEqual(crop.size, (192, 100))
        # Calibration must use crop aspect ratio rather than the full sheet ratio.
        calibrated = photo_cad.calibrate(SHAPE, 0, 1, 164, 100/192)
        generated = photo_cad.generate_and_check(calibrated)
        self.assertTrue(all(ok for _, ok in generated["checks"]))

    def test_all_failed_views_fall_back_to_manual(self):
        with patch("urllib.request.urlopen", side_effect=self.responses({}, {})):
            result = vision.recognize_views(self.png, self.config)
        self.assertIn("改用手动填写", result["error"])
        self.assertTrue(all(not view["geometry"] for view in result["views"]))

    def test_single_view_never_calls_view_detection_or_boxes(self):
        with patch("urllib.request.urlopen", return_value=Response(json.dumps(SHAPE))) as request, \
                patch("forge.vision.has_multiple_views") as count, patch("forge.vision.locate_views") as boxes:
            result = vision.recognize_views(self.png, self.config)
        request.assert_called_once()
        count.assert_not_called()
        boxes.assert_not_called()
        self.assertFalse(result["multiple"])
        self.assertEqual(result["views"][0]["geometry"], SHAPE)

    def test_service_failures_at_each_stage_return_manual_fallback(self):
        for stage in (0, 1, 2):
            for failure in (TimeoutError(), OSError("offline"), io.BytesIO(b'{"error":{"message":"hidden"}}')):
                with self.subTest(stage=stage, failure=type(failure).__name__):
                    responses = [Response("{}"), Response("3")][:stage] + [failure]
                    with patch("urllib.request.urlopen", side_effect=responses):
                        result = vision.recognize_views(self.png, self.config)
                    self.assertIn("手动填写", result["error"])
        with patch("urllib.request.urlopen") as request:
            result = vision.recognize_views(self.png, vision.VisionConfig())
        request.assert_not_called()
        self.assertIn("手动填写", result["error"])


UI_SCRIPT = '''
import streamlit as st
from ui.photo import render_photo
render_photo()
'''


class Upload:
    def __init__(self, data):
        self.data = data
    def getvalue(self):
        return self.data


class MultiViewUITests(VisionFixture, unittest.TestCase):

    def app(self, outcome):
        app = AppTest.from_string(UI_SCRIPT, default_timeout=20)
        with patch("ui.photo._config", return_value=self.config), \
                patch("streamlit.file_uploader", return_value=Upload(self.png)), \
                patch("forge.vision.recognize_views", return_value=outcome):
            app.run()
            app.button(key="photo_recognize").click().run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_selection_uses_crop_and_resets_confirmation_and_result(self):
        views = [{"box": b, "png": self.png, "geometry": SHAPE, "error": ""} for b in BOXES]
        app = self.app({"multiple": True, "views": views, "error": ""})
        with patch("ui.photo._config", return_value=self.config), \
                patch("streamlit.file_uploader", return_value=Upload(self.png)), \
                patch("forge.vision.recognize_views") as call:
            key = next(w.key for w in app.radio if w.label == "图纸视图")
            app.checkbox(key="photo_confirm").check().run()
            app.button(key="photo_generate").click().run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.session_state["photo_result"]["confirmation"]["view_box"], BOXES[0])
            app.radio(key=key).set_value(1).run()
            self.assertEqual(list(app.exception), [])
            self.assertFalse(app.checkbox(key="photo_confirm").value)
            self.assertNotIn("photo_result", app.session_state)
            call.assert_not_called()

    def test_all_failed_views_show_manual_button_without_exception(self):
        outcome = {"multiple": True, "views": [{"box": BOXES[0], "png": self.png,
                    "geometry": None, "error": "该视图识别失败"}], "error": "所有视图均未识别成功，请改用手动填写。"}
        app = self.app(outcome)
        self.assertTrue(any("手动填写" in w.value for w in app.warning))
        self.assertTrue(any(w.label == "改为手动填写" for w in app.button))


if __name__ == "__main__":
    unittest.main()
