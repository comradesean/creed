"""Links to folders, for tests of what follows them."""

import os
import sys
from pathlib import Path


def link(place: Path, target: Path) -> None:
    """A link to a folder. On Windows only a junction needs no special right."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(place))
    else:
        os.symlink(target, place)
