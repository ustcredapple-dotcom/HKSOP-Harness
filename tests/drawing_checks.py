"""Verify reference drawing grid registration, sheet metadata and review-only markings."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
from xml.etree import ElementTree as ET

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from hksop.design import design
from hksop.drawing import write_drawings


def check():
    project, *_ = design(json.loads((root / "examples/quickstart/399.json").read_bytes()))
    b = project["board"]
    count = round(b["widthMm"] * b["heightMm"] / b["pitchMm"] ** 2)
    with TemporaryDirectory() as directory:
        write_drawings(project, Path(directory))
        for name in ("review-board", "review-marking"):
            tree = ET.parse(Path(directory) / (name + ".svg"))
            labels = " ".join(tree.getroot().itertext())
            assert all(x in labels for x in ("未放行加工", "GB/T 1804-m", "Ra 3.2", "第一角法", "6H"))
            bores = tree.findall(".//{*}g[@class='bore']")
            assert len(bores) == count and all(len(group) == 2 for group in bores)
            locations = {(r.get("data-column"), r.get("data-row")) for r in bores}
            assert len(locations) == count
            if name.endswith("marking"):
                assert all(p["id"] in labels for p in project["parts"])
    print("PASS reference sheets, holes with center marks per drawing:", count)


if __name__ == "__main__":
    check()
