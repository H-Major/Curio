"""Maintainer tools and release sources shared with the acceptance worker."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "app/backend"
sys.path.insert(0, str(BACKEND / "src"))
