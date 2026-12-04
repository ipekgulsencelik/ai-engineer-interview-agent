"""`streamlit run <file>` works without the repo root on sys.path.

Streamlit puts only the script's folder on sys.path and the project is not
installed into the venv, so the entry points add the repo root themselves.
Each check runs in a fresh interpreter started outside the repository.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINTS = ["src/ui/app.py", "src/evaluation/phase2/annotate_app.py"]

PROBE = """
import sys
from streamlit.testing.v1 import AppTest
assert not any(p in ("", ".") or p.rstrip("/") == {root!r} for p in sys.path), sys.path
at = AppTest.from_file({script!r}, default_timeout=60).run()
errors = [e.value for e in at.exception]
print("MODULE_ERROR" if any("No module named 'src'" in e for e in errors) else "OK")
"""


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_entrypoint_imports_src_from_any_directory(entrypoint: str, tmp_path: Path) -> None:
    code = PROBE.format(root=str(ROOT), script=str(ROOT / entrypoint))
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],  # -I: no cwd or PYTHONPATH on sys.path
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        encoding="utf-8",
    )
    assert result.stdout.strip().endswith("OK"), result.stdout + result.stderr
