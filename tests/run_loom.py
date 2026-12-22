"""Run loom as `python3 loom.py` does, but imported, so Python reuses its compiled copy (loom.py is long: compiling it
takes longer than most commands). Tests that need the script itself still start LOOM."""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts")
import loom  # noqa: E402

sys.exit(loom.main())
