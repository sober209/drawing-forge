"""Deterministic extraction, independent tamper checks and local real-image regression."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ezdxf
from PIL import Image,ImageDraw

from forge import outline,photo_parts,vision


def fixture():
    image=Image.new('L',(360,250),'white');draw=ImageDraw.Draw(image)
    draw.polygon([(35,35),(325,35),(325,215),(35,215)],outline=0,width=3)
    draw.ellipse((145,95,195,145),outline=0,width=3)
    data=io.BytesIO();image.save(data,'PNG');return data.getvalue()


def dimensions(width,height):
    return [photo_parts.evidence('width',width,'用户确认总宽','main',True),photo_parts.evidence('height',height,'用户确认总高','main',True)]


class PhotoEngineTests(unittest.TestCase):
    def test_adaptive_trace_and_real_dxf_roundtrip(self):
        traced=outline.trace(fixture())
        self.assertTrue(6<=len(traced['outline'])<=40)
        self.assertTrue(traced['holes'])
        facts=photo_parts.compile_trace(traced,dimensions(290,180),classification_confirmed=True,circle_indices=[0])
        result=photo_parts.generate(facts)
        self.assertTrue(result['passed'],result['checks'])
        self.assertEqual(len(result['checks']),4)
        self.assertEqual(result['facts']['thresholds']['diameter_mm'],.01)
        json.dumps({k:v for k,v in result.items() if k not in ('png','dxf')})

    def test_anisotropic_target_cannot_stretch_raster_into_success(self):
        traced=outline.trace(fixture())
        result=photo_parts.generate(photo_parts.compile_trace(traced,dimensions(290,230),classification_confirmed=True))
        self.assertFalse(result['passed'])
        self.assertFalse(result['checks'][2]['ok'])
        self.assertTrue(result['checks'][3]['ok'])

    def test_file_readback_detects_tampered_diameter_width_and_open_contour(self):
        traced=outline.trace(fixture())
        facts=photo_parts.compile_trace(traced,dimensions(290,180),classification_confirmed=True,circle_indices=[0])
        result=photo_parts.generate(facts)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'tampered.dxf';path.write_bytes(result['dxf'])
            doc=ezdxf.readfile(path);msp=doc.modelspace()
            circle=msp.query('CIRCLE')[0];circle.dxf.radius+=.1
            poly=msp.query('LWPOLYLINE')[0];points=list(poly.get_points('xy'));points=[(x*1.1,y) for x,y in points];poly.set_points(points);poly.closed=False
            doc.saveas(path)
            read=photo_parts.readback(path,facts)
        self.assertFalse(read['passed'])
        self.assertEqual([c['ok'] for c in read['checks']],[False,False,False,False])

    def test_geometry_and_dimensions_require_confirmation(self):
        traced=outline.trace(fixture())
        with self.assertRaises(photo_parts.PhotoPartsError):photo_parts.compile_trace(traced,dimensions(290,180))
        d=dimensions(290,180);d[1]['confirmed']=False
        with self.assertRaises(photo_parts.PhotoPartsError):photo_parts.compile_trace(traced,d,classification_confirmed=True)
        with self.assertRaises(photo_parts.PhotoPartsError):photo_parts.compile_trace(traced,dimensions(290,180),classification_confirmed=True,circle_indices=[999])

    def test_labels_mapped_explicitly_and_template_uses_existing_render(self):
        view={'projection':'main','shape_guess':'plate','labels':[{'raw':'200','at_x':.5,'at_y':1.},{'raw':'120','at_x':1.,'at_y':.5},{'raw':'6','at_x':0.,'at_y':.2}]}
        dims=photo_parts.label_mapping(view,{'length':0,'width':1,'thickness':2})
        self.assertEqual(dims[0]['source'],'标注 200')
        facts=photo_parts.compile_template(view,dims,material='Q235B',qty=1,holes=[],raster_ratio=200/120)
        self.assertTrue(photo_parts.generate(facts)['passed'])
        with self.assertRaises(photo_parts.PhotoPartsError):photo_parts.compile_template(view,dims[:1],material='Q235B',qty=1,holes=[],raster_ratio=1)

    def test_flange_compiles_exact_bulge_outer_boundary(self):
        view={'projection':'main','shape_guess':'flange'}
        d=[photo_parts.evidence(p,v,'用户确认','main',True) for p,v in [('od',160),('id',50),('thickness',10)]]
        result=photo_parts.generate(photo_parts.compile_template(view,d,material='Q235B',qty=1,holes=[],raster_ratio=1))
        self.assertTrue(result['passed'],result['checks'])
        self.assertAlmostEqual(result['measured_mm'][0],160,places=5)

    def test_read_labels_never_calls_contour_model(self):
        payload={'views':[{'box':[0,0,1,1],'projection':'main','labels':[{'raw':'284','at_x':.5,'at_y':1.}],
                           'shape_guess':'other','description':'阶梯轮廓'}]}
        with patch('forge.vision._request_content',return_value=json.dumps(payload)) as http,patch('forge.vision.recognize') as old:
            actual=vision.read_drawing_facts(fixture(),vision.VisionConfig('fake','https://fake.invalid','test'))
        old.assert_not_called();self.assertEqual(actual,payload)
        self.assertIn('不描边',http.call_args.args[2])

    def test_actual_box2_bytes_trace_and_readback_reject_wrong_height(self):
        path=Path(r'D:\DSH\deepseek-harness\default-workspace\_tmp\e2e_multi\box2.png')
        if not path.exists():self.skipTest('Private real-photo fixture unavailable on this host; set up local acceptance samples.')
        traced=outline.trace(path.read_bytes())
        self.assertAlmostEqual(traced['raster_ratio'],2.28125,places=4)
        facts=photo_parts.compile_trace(traced,dimensions(284,164),classification_confirmed=True)
        result=photo_parts.generate(facts)
        self.assertFalse(result['passed']);self.assertAlmostEqual(result['measured_mm'][1],124.49315068,places=4)
        self.assertEqual([c['ok'] for c in result['checks']],[True,True,False,True])

    def test_real_sheet_bytes_and_cached_labels_complete_four_checks(self):
        root=Path(__file__).resolve().parents[1]
        source=Path(r'D:\DSH\.dsh\attachments\v1\objects\a9\a9997a779b6f750c01bd87e7a23522c70cbc07b5099499344a7f22b2f96c0be1')
        cache=root/'out/photo-engine/labels-1.json'
        if not source.exists() or not cache.exists():self.skipTest('Private image and cached label observation unavailable.')
        metadata=json.loads(cache.read_text(encoding='utf-8'))
        view=next(v for v in photo_parts.prepare(source.read_bytes(),metadata) if v['projection']=='top')
        d=dimensions(284,164)
        circles={i:photo_parts.evidence(f'circle_{i}_diameter',v,'人工确认原图直径标注','top',True) for i,v in enumerate([42,54,42,32])}
        facts=photo_parts.compile_trace(view['trace'],d,classification_confirmed=True,circle_indices=[0,1,2,3],circle_dimensions=circles)
        result=photo_parts.generate(facts)
        self.assertEqual([c['ok'] for c in result['checks']],[True]*4)
        self.assertEqual(result['checks'][1]['actual']['diameters_mm'],[42,54,42,32])
        self.assertAlmostEqual(result['measured_mm'][1],165.537340619,places=5)


if __name__=='__main__':unittest.main()
