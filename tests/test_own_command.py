"""The commands in the texts of the server work where they are read."""

import subprocess
import sys
from pathlib import Path

import pytest

from acb.own_command import own_command


@pytest.fixture
def python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """That of an installation in the folder where one is, which is not the one on the path."""
    folder = tmp_path / "server" / ".venv" / "Scripts"
    path = folder / ("python.exe" if sys.platform == "win32" else "python")
    folder.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(path))
    return path


def test_the_python_of_this_folder(python: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(python.parent.parent.parent)
    short = ".venv\\Scripts\\python" if sys.platform == "win32" else ".venv/Scripts/python"
    assert own_command("logs --follow") == f"{short} -m acb logs --follow"


def test_the_python_of_another_folder(
    python: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "other").mkdir()
    monkeypatch.chdir(tmp_path / "other")
    assert str(python).removesuffix(".exe") in own_command("check")


def test_an_activated_python(python: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: str(python))
    assert own_command("check") == "python -m acb check"


def test_a_command_takes_the_same_settings() -> None:
    assert own_command("accounts list", None) == own_command("accounts list")
    named = own_command("accounts list", Path("other.toml"))
    assert named == f"{own_command('accounts list')} --config other.toml"
    quoted = own_command("check", Path("my server/acb.toml"))
    quote = '"' if sys.platform == "win32" else "'"
    assert quoted.endswith(f" --config {quote}{Path('my server/acb.toml')}{quote}")


@pytest.mark.skipif(sys.platform != "win32", reason="only there it is for PowerShell")
def test_powershell_can_run_one_with_a_space() -> None:
    """The real one, from a folder in which it is not."""
    program = (
        "import sys; from pathlib import Path; from acb.own_command import own_command;"
        "print(own_command('--help'))"
    )
    root = Path(sys.executable).anchor
    line = subprocess.run(
        [sys.executable, "-c", program], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()
    shown = subprocess.run(
        ["powershell", "-NoProfile", "-Command", line],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "overlay" in shown.stdout
