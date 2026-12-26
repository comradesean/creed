"""The server's own commands as whoever runs it can type them.

A text that says `python -m acb` helps nobody in the folder of the server: the `python` found there
is another one, which does not know `acb`.
"""

import os
import shlex
import shutil
import sys
from pathlib import Path


def own_command(rest: str) -> str:
    """The command `rest`, such as `logs --follow`, for the Python that runs now and for the folder
    in which it was started."""
    return f"{_python()} -m acb {rest}"


def _python() -> str:
    path = sys.executable
    found = shutil.which("python")
    if not path or (found and os.path.normcase(found) == os.path.normcase(path)):
        return "python"
    if Path(path).is_relative_to(Path.cwd()):
        path = os.path.relpath(path)
    if sys.platform != "win32":
        return shlex.quote(path)
    path = path.removesuffix(".exe")
    # As PowerShell wants it.
    return f'& "{path}"' if " " in path else path
