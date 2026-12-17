"""Offline workspace import fixtures. No vendor assets are needed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from architecture.migrate import BOARD, GRAPH, restore
from architecture.workspace import import_workspace, index_workspace
from language.hksop07 import period_core as core


def write(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(obj), encoding="utf8")


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "source"
        self.dest = self.base / "result"
        self.project = self.root / "projects/sample"
        self.raw = dict(format=BOARD, version=1, catalogVersion="A",
                        layout=dict(board=dict(registeredBoardId="b", registeredBoardRevision="r"),
                                    instances=[dict(id="M", kitId="k")]),
                        catalogReferenced=[dict(id="k", revision="v")])
        self.cat = dict(version="A", components=[dict(id="x", model="test")],
                        kits=[dict(id="k", revision="v", components=[dict(componentId="x", quantity=1)])],
                        registeredBoards=[dict(id="b", revision="r")])
        write(self.root / "library/catalog.json", self.cat)
        write(self.project / "project.zzoptics.json", self.raw)
        write(self.project / "library-lock.json", dict(declaredCatalogVersion="A"))

    def test_lock_and_bom(self):
        def project():
            return index_workspace(self.root)["projects"]["projects/sample"]
        self.assertEqual(project()["status"], "revision_match")
        self.assertEqual(project()["compatibility"], "unknown")
        write(self.project / "library-lock.json", dict(declaredCatalogVersion="old"))
        self.assertEqual(project()["status"], "review")
        self.cat["components"].clear()
        write(self.root / "library/catalog.json", self.cat)
        self.assertEqual(project()["instances"]["M"]["status"], "bom_gap")
        self.assertEqual(index_workspace(self.root)["bom_gaps"][0]["componentId"], "x")
        self.cat["kits"].clear()
        write(self.root / "library/catalog.json", self.cat)
        self.assertEqual(project()["instances"]["M"]["status"], "missing_kit")

    def test_copy_and_read_back(self):
        other = self.base / "other"
        write(other / "bundle/step1/trace.json", dict(format=GRAPH, nodes=[], links=[]))
        write(other / "bundle/step2/input.zzoptics.json", self.raw)
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        index = import_workspace(self.root, self.dest, extra=other)
        self.assertEqual(index, core.loads((self.dest / "index.json").read_text()))
        self.assertEqual(len(index["documents"]), 3)
        self.assertNotIn(str(self.base), str(index))
        for path, info in index["documents"].items():
            self.assertTrue(info["restore_verified"])
            result = restore(core.loads((self.dest / path).read_text()))
            if info["source_format"] == BOARD:
                self.assertEqual(result, self.raw)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        with self.assertRaises(FileExistsError):
            import_workspace(self.root, self.dest)
        with self.assertRaises(ValueError):
            import_workspace(self.root, self.root / "nested")

    def test_no_completion_marker_on_unportable_source(self):
        self.raw["resource"] = str(self.root.resolve())
        write(self.project / "project.zzoptics.json", self.raw)
        with self.assertRaises(ValueError):
            import_workspace(self.root, self.dest)
        self.assertFalse((self.dest / "index.json").exists())
