"""Imports for 6T scripts launched directly, including the packaged Mac copy."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.pr13 import retail
from tools.host import cross, fdt, host_resources, host_work, kgzip
