"""通过实际 DXF 文件验证出图、回读、验收和参数校验。"""

from pathlib import Path
import tempfile
import unittest

import ezdxf

import cli
from forge.extract import extract
from forge.oqa import audit, summary
from forge.render import build
from forge.schema import Manifest, ManifestError


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class RegressionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="drawing-forge-regression-")
        self.addCleanup(temporary.cleanup)
        self.workdir = Path(temporary.name)

    def build_example(self, filename):
        manifest = Manifest.load(EXAMPLES / filename)
        dxf = build(manifest, self.workdir / Path(filename).with_suffix(".dxf"))
        return manifest, dxf

    def assert_check_failed(self, checks, name):
        matches = [check for check in checks if check.name == name]
        self.assertEqual(len(matches), 1, f"检查项应唯一存在：{name}")
        self.assertFalse(matches[0].ok, matches[0].as_dict())
        self.assertEqual(matches[0].severity, "hard")

    def test_examples_have_no_hard_errors(self):
        for filename in (
            "flange_160.json",
            "plate_200x120.json",
            "bracket_120x80.json",
        ):
            with self.subTest(example=filename):
                manifest, dxf = self.build_example(filename)
                checks = audit(manifest, extract(dxf))
                self.assertEqual(
                    summary(checks)["硬性错误"],
                    0,
                    [check.as_dict() for check in checks if not check.ok],
                )
                self.assertEqual(summary(checks)["结论"], "本次检查全部通过")

    def test_deleted_hole_fails_bolt_count_and_delivery(self):
        manifest, dxf = self.build_example("flange_160.json")
        cli.tamper(dxf)

        facts = extract(dxf)
        self.assertEqual(len(facts.hole_circles()), manifest.hole_n - 1)
        checks = audit(manifest, facts)
        self.assert_check_failed(checks, "螺栓孔数")
        self.assertEqual(summary(checks)["结论"], "检查未通过（存在硬性错误）")

    def test_audit_only_without_manifest_reads_structure(self):
        """外部图纸只读模式：不给 manifest 也能读结构，且不冒充尺寸判定。"""
        _manifest, dxf = self.build_example("flange_160.json")
        rc = cli.main(["--audit-only", "--dxf", str(dxf), "--out", str(self.workdir)])
        self.assertEqual(rc, 0)
        self.assertTrue((self.workdir / "flange_160.read-report.json").exists())

    def test_shifted_hole_group_fails_pcd(self):
        manifest, dxf = self.build_example("flange_160.json")
        before = extract(dxf).hole_circles()
        cli.shift_holes(dxf, 3)

        facts = extract(dxf)
        after = facts.hole_circles()
        self.assertEqual(len(after), manifest.hole_n)
        for original, shifted in zip(before, after):
            self.assertAlmostEqual(shifted["x"], original["x"] + 3)
            self.assertAlmostEqual(shifted["y"], original["y"])
            self.assertAlmostEqual(shifted["r"], original["r"])
        self.assert_check_failed(audit(manifest, facts), "分布圆 PCD")

    def test_mixed_hole_diameters_fail_even_when_average_matches(self):
        manifest, dxf = self.build_example("flange_160.json")
        doc = ezdxf.readfile(str(dxf))
        holes = list(doc.modelspace().query('CIRCLE[layer=="HOLE"]'))
        self.assertEqual(len(holes), manifest.hole_n)
        holes[0].dxf.radius = 5
        holes[1].dxf.radius = 7
        doc.saveas(dxf)

        facts = extract(dxf)
        diameters = [circle["r"] * 2 for circle in facts.hole_circles()]
        self.assertEqual(len(diameters), manifest.hole_n)
        self.assertIn(10, diameters)
        self.assertIn(14, diameters)
        self.assertAlmostEqual(sum(diameters) / len(diameters), manifest.hole_d)
        self.assert_check_failed(audit(manifest, facts), "螺栓孔径")

    def test_offset_inner_circle_fails_concentricity(self):
        manifest, dxf = self.build_example("flange_160.json")
        doc = ezdxf.readfile(str(dxf))
        outlines = list(doc.modelspace().query('CIRCLE[layer=="OUTLINE"]'))
        self.assertEqual(len(outlines), 2)
        inner = min(outlines, key=lambda circle: circle.dxf.radius)
        center = inner.dxf.center
        inner.dxf.center = (center.x + 1, center.y, center.z)
        doc.saveas(dxf)

        self.assert_check_failed(audit(manifest, extract(dxf)), "内外圆同心")

    def test_plate_hole_crossing_outline_is_rejected(self):
        data = Manifest.load(EXAMPLES / "plate_200x120.json").dump()
        # 孔心仍在板内，但半径使孔越过右侧轮廓。
        data["holes"] = [{"d": 8, "x": data["length"] / 2 - 1, "y": 0}]
        with self.assertRaises(ManifestError):
            Manifest.from_dict(data)

    def test_flange_holes_intersecting_bore_are_rejected(self):
        data = Manifest.load(EXAMPLES / "flange_160.json").dump()
        # PCD 与内孔直径相等，螺栓孔会切入内孔。
        data["pcd"] = data["id"]
        with self.assertRaises(ManifestError):
            Manifest.from_dict(data)

    def test_examples_annotations_are_attributed(self):
        """干净样例的标注必须全部可归因、关键尺寸不缺标注。"""
        for filename in (
            "flange_160.json",
            "plate_200x120.json",
            "bracket_120x80.json",
        ):
            with self.subTest(example=filename):
                manifest, dxf = self.build_example(filename)
                checks = audit(manifest, extract(dxf))
                for c in checks:
                    if c.name in ("标注一致", "标注缺失") and not c.ok:
                        self.fail(f"{filename}: {c.as_dict()}")

    def test_tampered_dim_fails_annotation_consistency(self):
        """几何没动、标注被改错：硬性「标注一致」+ 提示「标注缺失」。"""
        manifest, dxf = self.build_example("plate_200x120.json")
        msg = cli.tamper_dim(dxf, 150)
        self.assertIn("150", msg)

        checks = audit(manifest, extract(dxf))
        self.assert_check_failed(checks, "标注一致")
        missing = [c for c in checks if c.name == "标注缺失" and "板长" in c.expected]
        self.assertEqual(len(missing), 1)
        self.assertFalse(missing[0].ok)
        self.assertEqual(missing[0].severity, "soft")
        self.assertEqual(summary(checks)["结论"], "检查未通过（存在硬性错误）")


if __name__ == "__main__":
    unittest.main()
