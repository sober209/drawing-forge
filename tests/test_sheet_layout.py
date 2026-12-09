"""Read generated DXF extents independently to catch annotation collisions."""
import tempfile
import unittest
from pathlib import Path

import ezdxf
from ezdxf import bbox

from forge import intake, workbench
from forge.extract import extract
from forge.oqa import audit, summary
from forge.render import build
from forge.schema import Manifest


class SheetLayoutTests(unittest.TestCase):
    def test_large_plate_table_is_separate_and_real_dimensions_preserved(self):
        for length, width in ((200, 120), (300, 180), (380, 210), (600, 350)):
            with self.subTest(size=(length, width)), tempfile.TemporaryDirectory() as tmp:
                state = workbench.new_workspace()
                workbench.submit(state, f'矩形底板，四角各一个等径通孔，长{length}mm，宽{width}mm，板厚10mm，孔径12mm，孔心距边25mm，304，数量3件')
                manifest = Manifest.from_dict(intake.to_spec(state['draft']))
                path = build(manifest, Path(tmp)/'plate.dxf')
                msp = ezdxf.readfile(path).modelspace()
                # Projection-symbol centerlines are sheet furniture, not part geometry.
                geometry = bbox.extents([e for e in msp if e.dxf.layer in ('OUTLINE', 'HOLE', 'DIM', 'TEXT')])
                table = next(e for e in msp.query('LWPOLYLINE[layer=="TITLE"]')
                             if abs(bbox.extents([e]).size.x - 88) < .01
                             and abs(bbox.extents([e]).size.y - 32.5) < .01)
                table_box = bbox.extents([table])
                self.assertGreater(table_box.extmin.x - geometry.extmax.x, 8)
                sheet_box = bbox.extents([next(iter(msp.query('LWPOLYLINE[layer=="TITLE"]')))])
                self.assertGreater(geometry.extmin.y, 74)
                self.assertLess(geometry.extmax.y, sheet_box.extmax.y - 12)
                self.assertLess(table_box.extmax.x, sheet_box.extmax.x - 5)
                self.assertGreater(table_box.extmin.y, 74)
                outline = bbox.extents(msp.query('LWPOLYLINE[layer=="OUTLINE"]'))
                self.assertAlmostEqual(outline.size.x, length)
                self.assertAlmostEqual(outline.size.y, width)
                self.assertEqual(summary(audit(manifest, extract(path)))['硬性错误'], 0)
                if length == 300:
                    self.assertTrue(any(e.dxf.text == 'A2' for e in msp.query('TEXT')))
