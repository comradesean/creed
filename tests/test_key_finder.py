"""The `psn-key` command, called as the command line calls it. Every key and ticket is made here."""

from pathlib import Path

import pytest
from psn_tickets import psn_key, psn_ticket, record

from acb.__main__ import main
from acb.config import Config
from acb.key_finder import find_psn_key


def test_the_warning_comes_before_the_key_is_written(tmp_path: Path) -> None:
    key = psn_key()
    path = record(tmp_path / "a.acbcap", *(psn_ticket(key, serial=n) for n in (1, 2)))
    file = tmp_path / "data" / "psn_keys" / "90a1b2c3.pem"
    said: list[tuple[str, bool]] = []

    def say(line: str) -> None:
        said.append((line, file.exists()))

    assert find_psn_key(Config(data=tmp_path / "data"), [path], None, say)
    [warning] = [i for i, (line, _) in enumerate(said) if "believe whoever" in line]
    [written] = [i for i, (line, _) in enumerate(said) if "is now in" in line]
    assert warning < written
    assert not said[warning][1] and said[written][1]
    assert file.read_bytes() == key.pem


def test_it_tells_whether_a_key_is_in_place(tmp_path: Path) -> None:
    key = psn_key()
    config = Config(data=tmp_path / "data")
    lines: list[str] = []
    alone = record(tmp_path / "a.acbcap", psn_ticket(key))
    assert not find_psn_key(config, [alone], None, lines.append)
    assert lines[-1].startswith("error: ")
    both = record(tmp_path / "b.acbcap", psn_ticket(key, serial=2))
    assert find_psn_key(config, [alone, both], "90a1b2c3", lines.append)
    assert find_psn_key(config, [alone, both], None, lines.append)  # it is there already
    assert not any("\n" in line for line in lines)


def test_a_recording_that_cannot_be_read_is_told_on_standard_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = tmp_path / "acb.toml"
    settings.write_text("[server]\ndata = 'data'\n", encoding="utf-8")
    key = psn_key()
    whole = record(tmp_path / "whole.acbcap", *(psn_ticket(key, serial=n) for n in (1, 2)))
    cut_off = tmp_path / "cut-off.acbcap"
    cut_off.write_bytes(whole.read_bytes()[:-1])
    missing = tmp_path / "missing.acbcap"
    main(["psn-key", "--config", str(settings), str(missing), str(cut_off), str(whole)])
    shown = capsys.readouterr()
    first, second = shown.err.splitlines()
    assert first.startswith(f"{missing}: ")
    assert second.startswith("cut-off.acbcap: record cut off")
    assert "missing.acbcap" not in shown.out
    assert "cut-off.acbcap" not in shown.out
    assert shown.out.startswith("2 recordings with ")
