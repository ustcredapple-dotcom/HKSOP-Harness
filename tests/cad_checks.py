"""Open geometry only. No external catalog, assets or native runtime."""

from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hksop.cad import export_cad


def link():
    parts = [
        dict(
            id=key,
            type=kind,
            center=[x, 37.5, 35],
            size=[18, 18, 18],
            axis=[1, 0, 0],
            holes=[[x, 37.5]],
            apertureMm=5,
        )
        for x, key, kind in [
            (12.5, "in", "FiberSource"),
            (112.5, "out", "FiberCoupler"),
            (62.5, "reserve", "Shutter"),
        ]
    ]
    path = dict(
        id="p",
        nodes=["in", "out"],
        reserve="reserve",
        points=[p["center"][:] for p in parts[:2]],
        radiusMm=1,
    )
    return dict(
        format="hksop-reference-v1",
        manufacturing_released=False,
        parts=parts,
        paths=[path],
        board=dict(widthMm=125, heightMm=75, thicknessMm=12.5, pitchMm=25),
    )


class CadTest(unittest.TestCase):
    def test_refuse_release(self):
        with self.assertRaises(ValueError):
            export_cad(dict(link(), manufacturing_released=True), None)

    @unittest.skipUnless(find_spec("OCP"), "OCP bindings not installed")
    def test_grid_and_ports(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            report = export_cad(link(), out)
            self.assertTrue(report["verifiedByReadback"])
            self.assertFalse(report["manufacturing_released"])
            self.assertEqual(report["reservedOnly"], ["reserve"])
            self.assertEqual((report["bodyCount"], report["holeCount"]), (5, 15))
            self.assertGreater(report["beamClearanceLowerBoundMm"], 0)
            self.assertEqual(report, json.loads((out / "reference-cad.json").read_bytes()))
            for name, sha in report["sha256"].items():
                self.assertEqual(sha, sha256((out / name).read_bytes()).hexdigest())
                self.assertIn(b"NOT FOR FABRICATION", (out / name).read_bytes())
            for field, value in [
                ("apertureMm", 1.0),
                ("holes", [[11, 37.5]]),
                ("center", [12.5, 37.5, 32.0]),
            ]:
                project = deepcopy(link())
                project["parts"][0][field] = value
                with self.assertRaises(ValueError):
                    export_cad(project, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-cad", action="store_true")
    if parser.parse_args().require_cad and not find_spec("OCP"):
        parser.error("Missing cadquery-ocp")
    unittest.main(argv=[sys.argv[0]], verbosity=2)
