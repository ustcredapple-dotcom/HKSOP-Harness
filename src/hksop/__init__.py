"""Public design workflow. No library lookup or network activity on import."""
from pathlib import Path
import sys

# A source checkout also exposes the language and the offline component library.
_root = Path(__file__).resolve().parents[2]
if (_root / "harness.py").is_file() and str(_root) not in sys.path:
    sys.path.insert(0, str(_root))
