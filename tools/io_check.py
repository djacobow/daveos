#!/usr/bin/env python3
"""Check DaveOS IO descriptions and write reports and graphs (tools/daveos_io)."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from daveos_io.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
