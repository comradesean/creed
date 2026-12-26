"""The server's own commands as whoever runs it can type them.

A text that says `python -m acb` helps nobody in the folder of the server: the `python` found there
is another one, which does not know `acb`.
"""

import os
import re
import shlex
import shutil
import sys
from pathlib import Path


def own_command(rest: str, settings: Path | None = None) -> str:
    """The command `rest`, such as `logs --follow`, for the Python that runs now and for the folder
    in which it was started. It takes the `settings`, if they are given."""
    return f"{_python()} -m acb {rest}{options_for(settings)}"


def options_for(settings: Path | None) -> str:
    """What a command needs to take the same settings."""
    if settings is None:
        return ""
    text = str(settings)
    if sys.platform != "win32":
        return f" --config {shlex.quote(text)}"
    return f' --config "{text}"' if re.search(r"[^\w.:\\/-]", text) else f" --config {text}"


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
