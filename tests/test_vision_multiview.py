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
    def test_photo_freeform_sizes_preserve_units_and_explicit_revision(self):
        from ui.photo import _dimension_from_messages
        messages=['我要做零件，宽28.4厘米，高164mm。']
        self.assertEqual(_dimension_from_messages(messages,'width','B')[0],284)
        self.assertEqual(_dimension_from_messages(messages,'height','B')[0],164)
        with self.assertRaises(ValueError):
            _dimension_from_messages(messages+['高170毫米'],'height','B')
        self.assertEqual(_dimension_from_messages(messages+['高度改为170毫米'],'height','B')[0],170)
        self.assertIsNone(_dimension_from_messages(['高164'],'height','B'))
        with self.assertRaises(ValueError):
            _dimension_from_messages(['高-164毫米'],'height','B')
    def test_selection_marks_old_result_stale_without_request(self):
        from forge import outline
        from PIL import ImageDraw
        picture=Image.new('L',(400,200),'white');draw=ImageDraw.Draw(picture);draw.rectangle((30,30,370,170),outline=0,width=3)
        output=io.BytesIO();picture.save(output,'PNG');self.png=output.getvalue()
        meta={'views':[{'box':[0,0,1,1],'projection':p,'labels':[],'shape_guess':'other','description':'测试单视图'} for p in ('main','top')]}
        with patch('ui.photo._config',return_value=self.config),patch('streamlit.file_uploader',return_value=Upload(self.png)),patch('forge.vision.read_drawing_facts',return_value=meta) as call:
            app=AppTest.from_string(UI_SCRIPT,default_timeout=20).run()
            app.button(key='photo_recognize').click().run()
            self.assertEqual(list(app.exception),[])
            text=next(w for w in app.text_area if w.label=='补充或修改尺寸');text.input('总宽340毫米，总高140毫米')
            next(b for b in app.button if b.label=='补充到本视图').click().run()
            for w in app.selectbox:
                if w.label.endswith('依据'):w.set_value('使用补充文字')
            app.run()
            next(w for w in app.checkbox if w.label.startswith('我已核对全部孔候选')).check().run()
            next(w for w in app.checkbox if w.label.startswith('我已确认所选视图')).check().run()
            app.button(key='photo_generate').click().run()
            self.assertEqual(list(app.exception),[])
            self.assertTrue(app.session_state['photo_engine_result']['passed'])
            next(w for w in app.radio if w.label=='图纸视图').set_value(1).run()
            self.assertEqual(list(app.exception),[])
            self.assertTrue(any('已过期' in w.value for w in app.warning))
            self.assertTrue(app.button(key='photo_generate').disabled)
            self.assertEqual(call.call_count,1)

    def test_service_failure_has_manual_path_without_exception(self):
        with patch('ui.photo._config',return_value=self.config),patch('streamlit.file_uploader',return_value=Upload(self.png)),patch('forge.vision.read_drawing_facts',side_effect=vision.VisionError('视觉识别超时，请手动填写')):
            app=AppTest.from_string(UI_SCRIPT,default_timeout=20).run()
            app.button(key='photo_recognize').click().run()
            self.assertEqual(list(app.exception),[])
            self.assertTrue(any('手动填写' in w.value for w in app.warning))

    def test_failed_reread_clears_old_same_image_geometry_and_result(self):
        import hashlib,json
        from PIL import ImageDraw
        from forge import outline,photo_parts
        image=Image.new('RGB',(200,160),'white');ImageDraw.Draw(image).rectangle((20,20,180,140),outline='black',width=3)
        buffer=io.BytesIO();image.save(buffer,'PNG');self.png=buffer.getvalue()
        processed=vision.preprocess(self.png,binary=False);digest=hashlib.sha256(processed).hexdigest()
        traced=outline.trace(processed)
        view={'box':[0,0,1,1],'projection':'main','labels':[],'shape_guess':'other','description':'test',
              'png':processed,'trace':traced,'error':''}
        facts=photo_parts.compile_trace(traced,[photo_parts.evidence('width',160,'test','main',True),
              photo_parts.evidence('height',120,'test','main',True)],classification_confirmed=True)
        previous=photo_parts.generate(facts);previous['input_hash']=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest()
        app=AppTest.from_string(UI_SCRIPT,default_timeout=20)
        with patch('ui.photo._config',return_value=self.config), \
                patch('streamlit.file_uploader',return_value=Upload(self.png)), \
                patch('forge.vision.read_drawing_facts',side_effect=vision.VisionError('识图服务超时')):
            app.session_state['photo_engine']={'digest':digest,'mode':'读取视图与标注','views':[view]}
            app.session_state['photo_engine_result']=previous
            app.run()
            self.assertEqual(list(app.exception),[])
            app.button(key='photo_recognize').click().run()
        self.assertEqual(list(app.exception),[])
        self.assertNotIn('photo_engine',app.session_state)
        self.assertNotIn('photo_engine_result',app.session_state)
        self.assertTrue(any('识图服务超时' in warning.value for warning in app.warning))


if __name__ == '__main__':
    unittest.main()
