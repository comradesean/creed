"""The fixtures of these tests. What they hand out is in consoles.py."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

# For consoles.py and go_server.py, which the tests import.
sys.path.insert(0, str(Path(__file__).parent))

from consoles import Lobby

from acb.services.dispatcher import close_storage_failures


@pytest.fixture(autouse=True)
def _every_storage_failure_is_the_first() -> Iterator[None]:
    """The limit on their events is one for the whole program."""
    yield
    close_storage_failures()


@pytest.fixture(autouse=True)
def _cheap_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hash as the server makes it takes most of a second. tests/storage/test_passwords.py has
    those."""
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)


@pytest.fixture
def remap() -> bool:
    """The setting `rpcs3.peer_port_remap`, for a test to parametrize."""
    return False


@pytest.fixture
def lobby(remap: bool) -> Iterator[Lobby]:
    lobby = Lobby(remap)
    yield lobby
    lobby.database.close()
