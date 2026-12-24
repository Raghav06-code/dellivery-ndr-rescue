import sys
from pathlib import Path

# Ensure the repository root is importable so `from app...` works in tests.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
