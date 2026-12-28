#!/usr/bin/env python3
"""Keep the original standalone device tree comparison command."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.host.fdt import main

if __name__ == '__main__':
    raise SystemExit(main())
