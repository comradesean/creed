"""The fixtures of these tests. What they hand out is in consoles.py."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

# For consoles.py and go_server.py, which the tests import.
sys.path.insert(0, str(Path(__file__).parent))

from consoles import Lobby


@pytest.fixture
def remap() -> bool:
    """The setting `rpcs3.peer_port_remap`, for a test to parametrize."""
    return False


@pytest.fixture
def lobby(remap: bool) -> Iterator[Lobby]:
    lobby = Lobby(remap)
    yield lobby
    lobby.database.close()
