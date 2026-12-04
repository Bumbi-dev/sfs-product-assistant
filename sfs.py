"""Run the local product catalogue without installing the package."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from sfs_lookup.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
