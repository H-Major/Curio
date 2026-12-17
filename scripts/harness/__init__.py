"""Maintainer tools, never imported by the application or setup scripts."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "app/backend"
sys.path.insert(0, str(BACKEND / "src"))
