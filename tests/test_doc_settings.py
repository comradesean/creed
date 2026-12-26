"""The settings that the documents name are settings of the server.

`acb.example.toml` stands for `acb.config`: tests/test_config.py holds the two together.
"""

import re
import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from acb.config import ConfigError, load_config

_ROOT = Path(__file__).parents[1]
_NAME = re.compile(r"`([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)`")
_BLOCK = re.compile(r"^ *```toml\n(.*?)^ *```", re.MULTILINE | re.DOTALL)
_EVENT = re.compile(r"^\| `([a-z_.]+)` \|", re.MULTILINE)
_FILES = (".md", ".exe")
#: Columns of the database, whose table `accounts` is called as one of the settings.
_COLUMNS = {"accounts.avatar", "accounts.quote"}


def _documents() -> dict[str, str]:
    if not (_ROOT / ".git").exists():
        pytest.skip("this is not a checkout of git, which knows the files")
    listed = subprocess.run(
        ["git", "ls-files", "-z", "*.md"],
        cwd=_ROOT,
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    return {
        name: (_ROOT / name).read_text(encoding="utf-8")
        for name in listed.stdout.split("\0")
        if name and not name.startswith("docs/superpowers/")
    }


def _names(table: dict[str, Any], before: str = "") -> Iterator[str]:
    for key, value in table.items():
        yield before + key
        if isinstance(value, dict):
            yield from _names(value, f"{before}{key}.")


def _tables() -> dict[str, Any]:
    return tomllib.loads((_ROOT / "acb.example.toml").read_text(encoding="utf-8"))


def _wrong_names(text: str, events: set[str]) -> list[str]:
    """What looks like a setting and is none: it begins like one, or ends like one."""
    tables = _tables()
    # The example has `listen` in a comment, as its default follows `address`.
    settings = {*_names(tables), "server.listen"}
    keys = {name.rpartition(".")[2] for name in settings if "." in name}
    return [
        name
        for name in _NAME.findall(text)
        if (name.partition(".")[0] in tables or name.rpartition(".")[2] in keys)
        and name not in settings | events | _COLUMNS
        and not name.endswith(_FILES)
    ]


def _refusal(block: str, folder: Path) -> str | None:
    """Why the server would not take the block. One without a table may belong to any."""
    path = folder / "acb.toml"
    text = dedent(block)
    heads = [""] if re.search(r"^\[", text, re.MULTILINE) else [f"[{name}]\n" for name in _tables()]
    reason = None
    for head in heads:
        path.write_text(head + text, encoding="utf-8")
        try:
            load_config(path)
        except ConfigError as error:
            reason = str(error)
        else:
            return None
    return reason


def test_the_settings_named_in_a_text_exist() -> None:
    documents = _documents()
    events = set(_EVENT.findall(documents["docs/logging.md"]))
    wrong = [
        f"{name}: {each}" for name in documents for each in _wrong_names(documents[name], events)
    ]
    assert not wrong, "\n" + "\n".join(wrong)


def test_the_server_takes_each_block_of_settings(tmp_path: Path) -> None:
    blocks = [
        (name, block) for name, text in _documents().items() for block in _BLOCK.findall(text)
    ]
    assert blocks
    wrong = [f"{name}: {why}" for name, block in blocks if (why := _refusal(block, tmp_path))]
    assert not wrong, "\n" + "\n".join(wrong)


def test_a_wrong_name_is_seen() -> None:
    text = "`services.ticket_trust` `server.no_such` `server.titles` `server.started` `server.md`"
    assert _wrong_names(text, {"server.started"}) == ["services.ticket_trust", "server.no_such"]


def test_a_wrong_block_is_seen(tmp_path: Path) -> None:
    assert _refusal("  traffic_log = true\n", tmp_path) is None
    assert _refusal("  [server]\n  traffic_log = true\n", tmp_path) is None
    assert "no_such" in (_refusal("[server]\nno_such = 1\n", tmp_path) or "")
    assert _refusal("no_such = 1\n", tmp_path)
