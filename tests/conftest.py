"""Tests run the real queries against the committed graph.rl (read-only) for the fixed synthetic persona, Alex,
on demo_today 2026-12-05. Rebuild with `make graph` after changing data/."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import core  # noqa: E402


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch, tmp_path):
    monkeypatch.delenv("PERKGRAPH_TODAY", raising=False)
    # confirm_perks appends here: never the real private/user_perks.yaml (subprocesses inherit it via os.environ)
    monkeypatch.setenv("PERKGRAPH_USER_PERKS", str(tmp_path / "private" / "user_perks.yaml"))


@pytest.fixture(scope="session")
def conn():
    if not core.GRAPH.exists():
        pytest.fail("graph.rl missing: run `make graph`")
    with core.connect() as c:
        yield c
