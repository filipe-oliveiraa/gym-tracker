"""Write docs/openapi.json from the code (the test suite fails if it is out of date)."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(ROOT / "gym"))
from app.main import app  # noqa: E402

(ROOT / "docs" / "openapi.json").write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n")
print("docs/openapi.json written")
