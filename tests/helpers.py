"""Put src/ on sys.path so tests can import minidb without installing it."""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
SRC_TEXT = str(SRC)
if SRC_TEXT not in sys.path:
    sys.path.insert(0, SRC_TEXT)
