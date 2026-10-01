import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.masters import load_masters  # noqa: E402


@pytest.fixture(scope="session")
def masters():
    return load_masters(ROOT / "data")
