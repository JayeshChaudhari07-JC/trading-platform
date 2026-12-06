import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_frontend_modules_load_without_top_level_errors():
    """Every shared/page ES module must evaluate without throwing.

    Regression for the bare ``PY`` identifier in trading.js that broke the
    import graph and left the deployed SPA on its loading screen.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")

    result = subprocess.run(
        [node, str(REPO_ROOT / "tests" / "frontend_modules_smoke.mjs")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
