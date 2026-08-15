from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "resumes").mkdir()
    (tmp_path / "summaries").mkdir()
    return tmp_path
