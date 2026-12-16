"""Run the checked-out Harness with no installation or network access."""
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("HKSOP Harness requires Python 3.11 or newer.")
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from hksop.cli import main

if __name__ == "__main__":
    sys.exit(main())
