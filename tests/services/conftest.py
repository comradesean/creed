"""The fixtures of these tests. What they hand out is in consoles.py."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

# For consoles.py, which the tests import too.
sys.path.insert(0, str(Path(__file__).parent))

from consoles import Lobby


@pytest.fixture
def lobby() -> Iterator[Lobby]:
    lobby = Lobby()
    yield lobby
    lobby.database.close()
