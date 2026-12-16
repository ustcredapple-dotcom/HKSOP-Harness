"""Public, reproducible release-gate tests. Commercial models and network are never needed."""

import argparse
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SKILLS = Path(__file__).resolve().parents[1] / "plugins/hksop-step3-manufacture/skills"
sys.path[:0] = [str(SKILLS / name / "scripts") for name in ("json-to-3d-verify", "export-packages")]
from export_packages import packages
from prepare_geometry import select_head, focus_extension
from strict_evidence import bind, sha, verify_strict

HAS_OCP = find_spec("OCP") is not None


def encoded(obj):
    return json.dumps(obj, allow_nan=False).encode()


def freeze(project, req, selection, geometry):
    return bind(*map(encoded, (project, req, selection, geometry)))


def fixture():
    project = dict(
        layout=dict(
            board=dict(
                widthMm=50,
                heightMm=30,
                pitchMm=25,
                edgeOffsetMm=12.5,
                mountingHoles=[dict(columnIndex=0, rowIndex=0)],
            ),
            instances=[
                dict(id=key, xMm=x, yMm=5, kitId=kit)
                for x, key, kit in [(5, "A", "aom"), (35, "B", "trap")]
            ],
        )
    )
    ref = sha(encoded(project))
    req = dict(
        projectSha256=ref,
        valid=True,
        assumptions=[],
        checks=[dict(name="power", passed=True)],
        coverage=dict(sweeps=["adjust"], reservations=["space"], sideBeams=["zero"]),
    )
    choice = dict(
        projectSha256=ref,
        review=[],
        manufacturing_released=True,
        mechanicalCandidates={
            n["id"]: dict(kitId=n["kitId"], count=1) for n in project["layout"]["instances"]
        },
    )
    zero = dict(
        id="zero",
        kind="zeroOrder",
        source="A",
        hit="B",
        datumEvidence="registered planes",
        a=[5, 5, 5],
        b=[35, 5, 5],
        rangeMm=30.0,
        wavelengthNm=556.0,
        m2=1.0,
        index=1.0,
        q=[0.0, 100.0],
        qSagittal=[0.0, 90.0],
    )
    geometry = dict(
        projectSha256=ref,
        spatialSegments=[zero],
        audit=dict(
            sweeps=[dict(id="adjust", kind="insertion", moving=["B/0:body"], deltaMm=[2, 0, 0])],
            reservations=[dict(id="space", minMm=[12, 14, 4], sizeMm=[2, 2, 2])],
        ),
    )
    return project, req, choice, geometry


class Contract(unittest.TestCase):
    def test_registration_and_astigmatism(self):
        ray = fixture()[3]["spatialSegments"][0]
        legacy = dict(focus=dict(bflMm=5.677, lensFrontYmm=15))
        alt = dict(
            legacy, wavelengthRangeNm=[554, 557], lensModel="fixture", calibrationEvidence="fixture"
        )
        self.assertEqual(select_head(legacy, "B", [dict(ray, wavelengthNm=532.0)]), legacy)
        self.assertEqual(select_head(dict(bands=[legacy, alt]), "B", [ray]), alt)
        for records in [legacy, dict(bands=[alt, alt]), dict(alt, calibrationEvidence="")]:
            with self.assertRaises(ValueError):
                select_head(records, "B", [ray])
        extension = focus_extension(dict(id="B", rotationDeg=0), alt, ray, 0)
        self.assertEqual(extension["wavelengthNm"], 556.0)
        self.assertEqual(extension["qSagittal"], [30.0, 90.0])

    def test_block_unbound_or_unresolved(self):
        p, r, s, g = fixture()
        good = freeze(p, r, s, g)
        self.assertEqual(good["geometrySha256"], sha(encoded(g)))
        for i, update in [
            (0, dict(format="hksop-reference-v1")),
            (1, dict(assumptions=["nominal"])),
            (1, dict(checks=[dict(name="PER", passed=False)])),
            (2, dict(manufacturing_released=False)),
            (2, dict(review=["A"])),
            (2, dict(projectSha256="stale")),
            (3, dict(spatialSegments=[])),
            (3, dict(audit=dict(g["audit"], reservations=[]))),
        ]:
            args = list(fixture())
            args[i].update(update)
            if i == 0:
                for item in args[1:]:
                    item["projectSha256"] = sha(encoded(args[0]))
            with self.assertRaises(ValueError):
                freeze(*args)
        s["mechanicalCandidates"]["A"]["kitId"] = "wrong"
        with self.assertRaises(ValueError):
            freeze(p, r, s, g)
        with self.assertRaises(ValueError):
            verify_strict(dict(segments=["X"]), good)


@unittest.skipUnless(HAS_OCP, "OpenCascade Python bindings not installed")
class Cad(unittest.TestCase):
    @staticmethod
    def cube(x, y=0, width=1):
        from mechanical_audit import reserve_bodies

        return reserve_bodies([dict(id="box", minMm=[x, y, 0], sizeMm=[width] * 3)])[0][1]

    def test_collision_mates_and_motion(self):
        from mechanical_audit import mechanical_audit, sweep

        a = self.cube(0)
        rows = [("a", a, None), ("b", self.cube(1), None)]
        allowed = dict(sweeps=[], mates=[dict(pair=["a", "b"], reason="shared face")])
        self.assertTrue(mechanical_audit(rows, allowed)["valid"])
        self.assertFalse(mechanical_audit(rows, dict(sweeps=[]))["valid"])
        rows[1] = ("b", self.cube(0.9), None)
        result = mechanical_audit(rows, allowed)
        self.assertAlmostEqual(result["obstructions"][0]["overlapMm3"], 0.1)
        # Start, middle and end are clear. Only a subinterval intersects the 0.1 mm obstacle.
        for kind in ("translation", "insertion"):
            self.assertFalse(
                sweep(dict(kind=kind, deltaMm=[12, 0, 0]), a, self.cube(3, width=0.1), 0.0)["valid"]
            )
        motion = dict(kind="rotation", pivotMm=[0, 0, 0], axis=[0, 0, 1], angleDeg=180)
        self.assertFalse(sweep(motion, self.cube(3), self.cube(-0.5, 3), 0.0)["valid"])
        self.assertTrue(sweep(motion, self.cube(3), self.cube(12, 2), 0.1)["valid"])

    def test_step_clearance_and_export(self):
        # Substitute only the external native engine. STEP files, assembly, optical paths,
        # continuous sweeps, receipt checks and ZIPs all run through production routines.
        import check_3d_beam_clearance as checker
        from solid_scene import write_board, source, pose

        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            p, r, s, g = fixture()
            native = base / "core"
            (native / "library").mkdir(parents=True)
            (native / "library/catalog.json").write_bytes(
                encoded(dict(kits=[dict(id=i["kitId"], layout={}) for i in p["layout"]["instances"]]))
            )
            solid = self.cube(-1, -1, 2)[0].Moved(pose(z=4))
            step = base / "primitive.step"
            write_board(step, (solid, None))
            digest = sha(step.read_bytes())
            name = source(step, digest)[2][0][0]
            aperture = dict(
                name=name,
                index=0,
                centerSourceMm=[0, 0, 5],
                normalSourceXYZ=[1, 0, 0],
                clearRadiusMm=0.95,
                halfThicknessMm=1.0,
            )
            entry = dict(
                step=step.name,
                sha256=digest,
                datumEvidence="box origin",
                sourceToKit3x4=[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
                transmissiveOpticalLeaves=[aperture],
            )
            g["instances"] = dict(A=entry, B=entry)
            g["audit"]["sweeps"][0]["moving"] = ["B/0:" + name]
            native_ray = dict(g["spatialSegments"][0], id="primary", a=[5, 4.6, 5], b=[35, 4.6, 5])
            native_trace = encoded(dict(catalogVersion="test", segments=[native_ray]))
            args = SimpleNamespace(
                root=native,
                project=base / "project",
                requirements=base / "requirements",
                selection=base / "selection",
                geometry=base / "geometry",
                factor=1.5,
                margin=0.1,
                assembly=base / "assembly.step",
                board_step=base / "board.step",
                output=base / "clearance",
            )
            for path, obj in zip((args.project, args.requirements, args.selection), (p, r, s)):
                path.write_bytes(encoded(obj))

            def run(geometry):
                args.geometry.write_bytes(encoded(geometry))
                receipt = dict(format="hksop-beam-clearance-3d-v1", projectSha256=r["projectSha256"])
                with (
                    patch.object(checker, "resolve_node", return_value="fixture"),
                    patch.object(
                        checker.subprocess,
                        "run",
                        return_value=SimpleNamespace(returncode=0, stdout=native_trace),
                    ),
                ):
                    checker.check(args, receipt)
                return receipt

            offset = deepcopy(g)
            offset["spatialSegments"][0]["a"][0] += 2
            with self.assertRaises(ValueError):
                run(offset)
            blocked = deepcopy(g)
            blocked["audit"]["reservations"][0].update(minMm=[20, 4.95, 4.95], sizeMm=[0.1] * 3)
            self.assertEqual({b["segment"] for b in run(blocked)["obstructions"]}, {"zero"})
            self.assertFalse(args.assembly.exists())
            receipt = run(g)
            self.assertTrue(receipt["valid"])
            verify_strict(receipt, freeze(p, r, s, g))
            self.assertEqual(receipt["mechanicalAudit"]["pairs"], 6)
            self.assertGreater(len(source(args.assembly, receipt["assemblySha256"])[2]), 2)
            self.check_delivery(base, r, g)

    def check_delivery(self, base, req, geo):
        (base / "bom.json").write_bytes(
            encoded(
                dict(
                    projectSha256=req["projectSha256"],
                    lineItems=[
                        dict(
                            model="fixture",
                            description="test box",
                            quantity=1,
                            sources=[dict(source="fixture", quantity=1)],
                        )
                    ],
                )
            )
        )
        for f in ("drawing", "marking", "assembly-guide"):
            (base / f).write_text("TEST ONLY")
        manifest = base / "release.json"
        target = base / "out"

        def save(released):
            rows = []
            for audience, roles in [
                (["manufacturing", "customer"], ["project"]),
                ([], ["requirements", "selection", "geometry"]),
                (["manufacturing"], ["assembly", "board-step", "clearance", "drawing", "marking"]),
                (["customer"], ["bom", "assembly-guide"]),
            ]:
                for role in roles:
                    path = {
                        "assembly": "assembly.step",
                        "board-step": "board.step",
                        "bom": "bom.json",
                    }.get(role, role)
                    rows.append(
                        dict(
                            path=path,
                            sha256=sha((base / path).read_bytes()),
                            role=role,
                            audiences=audience,
                        )
                    )
            manifest.write_bytes(
                encoded(dict(revision="test", files=rows, manufacturing_released=released))
            )

        save(False)
        with self.assertRaises(ValueError):
            packages(manifest, target)
        packages(manifest, target, dry_run=True)
        self.assertFalse(list(target.glob("*.zip")))
        (base / "geometry").write_bytes(encoded(dict(geo, updated=True)))
        save(True)
        with self.assertRaises(ValueError):
            packages(manifest, target)
        (base / "geometry").write_bytes(encoded(geo))
        save(True)
        packages(manifest, target)
        self.assertEqual(len(list(target.glob("*.zip"))), 2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-cad", action="store_true")
    if parser.parse_args().require_cad and not HAS_OCP:
        parser.error("OCP is required")
    unittest.main(argv=[sys.argv[0]], verbosity=2)
