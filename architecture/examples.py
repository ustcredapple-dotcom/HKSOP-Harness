"""Versioned, packaged sample inputs for clients and Studio."""
from importlib.resources import files
from pathlib import Path


def read_example(name):
    if name not in ("requirements-399.json", "novel-rewrite.json", "locked-mirror.json"):
        raise ValueError("Unknown example")
    root = Path(__file__).resolve().parents[1]
    if (root / "harness.py").is_file():
        return (root / "examples" / name).read_bytes()
    return files("hksop_examples").joinpath(name).read_bytes()
