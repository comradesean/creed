"""The command `status`: what it tells of a server that runs, is silent or has stopped."""

import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from acb import status
from acb.__main__ import main
from acb.log import STATUS_FILE, OutputClosed
from acb.numbers import Numbers, SlowCall, Summary
from acb.status import NoNumbers, follow, look

OLD, RUN, NEWER = (f"2026-12-{day}-10-00-00" for day in (23, 24, 25))
NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)

NUMBERS = replace(
    Numbers(lambda: 0.0).summary(0.0),
    started="2026-12-25T09:55:00.000Z",
    written="2026-12-25T11:59:57.000Z",
    players_online=2,
    most_players_online=3,
    sessions=1,
    players_in_sessions=2,
    calls=12_345,
    calls_last_minute=67,
    calls_refused=8,
    calls_refused_last_minute=1,
    calls_failed=9,
    calls_failed_last_minute=2,
    call_ms_half=0.5,
    call_ms_95=20.0,
    call_ms_longest=1234.5,
    slowest_calls=(SlowCall("LinkAccount", 1, 1234.5), SlowCall("Login", 30, 12.25)),
    web_requests=57,
    web_failed=4,
    loop_late_ms=15.625,
    warnings=11,
    warnings_last_minute=3,
    errors=6,
    errors_last_minute=5,
    datagrams_dropped=21,
    requests_refused_busy=22,
    players_known=14,
    accounts_known=5,
    log_events_lost=23,
)


def local(when: datetime) -> str:
    return f"{when.astimezone():%Y-%m-%d %H:%M:%S}"


STARTED = local(datetime.fromisoformat(NUMBERS.started))
WRITTEN = local(datetime.fromisoformat(NUMBERS.written))


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    folder = tmp_path / "runs"
    folder.mkdir()
    return folder


def stamp(when: datetime) -> str:
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write(runs: Path, run: str = RUN, numbers: Summary = NUMBERS, **changes: Any) -> Path:
    folder = runs / run
    folder.mkdir(exist_ok=True)
    path = folder / STATUS_FILE
    path.write_bytes(replace(numbers, **changes).encode())
    return path


def shown(runs: Path, now: datetime = NOW) -> str:
    return look(runs, now).text()


def rows(text: str) -> dict[str, list[str]]:
    """The columns of each row, by its first."""
    found = [line.strip().split("  ") for line in text.splitlines()]
    return {line[0]: [each.strip() for each in line[1:] if each.strip()] for line in found}


# What the text says


def test_a_running_server(runs: Path) -> None:
    write(runs)
    found = look(runs, NOW)
    assert found.is_running
    text = found.text()
    first = f"The server has been running since {STARTED} (2 hours 4 minutes)."
    assert text.splitlines()[0] == found.sentence == first
    assert RUN in text
    assert WRITTEN in text
    table = rows(text)
    assert table["Online now"] == ["2 players"]
    assert table["In a match or a lobby"] == ["2 players, in 1 session"]
    assert table["The most at a time"] == ["3 players"]
    assert table["Known to the server"] == ["14 players and 5 Ubisoft accounts"]
    assert table["Half of the calls"] == ["at most 0.5 milliseconds"]
    assert table["95 of 100 calls"] == ["at most 20 milliseconds"]
    assert table["The slowest call"] == ["1.2 seconds"]
    assert table["The longest standstill"] == ["16 milliseconds"]
    assert table["LinkAccount"] == ["1.2 seconds", "1 call"]
    assert table["Login"] == ["12 milliseconds", "30 calls"]
    assert table["Calls answered"] == ["67", "12,345"]
    assert table["Calls refused, such as a wrong password"] == ["1", "8"]
    assert table["Calls failed by an error in the server"] == ["2", "9"]
    assert table["Warnings"] == ["3", "11"]
    assert table["Errors"] == ["5", "6"]
    assert table["Web requests answered"] == ["57"]
    assert table["Web requests failed by the server"] == ["4"]
    assert table["Packets dropped, as too many came"] == ["21"]
    assert table["Turned away, as the server was busy"] == ["22"]
    assert table["Events missing in the log"] == ["23"]
    assert f"python -m acb logs --run {RUN} --level warning" in text


def test_the_text_is_plain_and_narrow(runs: Path) -> None:
    write(runs)
    for changes in ({}, {"stopped": True}, {"written": NUMBERS.started}):
        write(runs, **changes)
        text = shown(runs)
        assert text.isascii()
        assert text.replace("\n", "").isprintable()
        assert max(map(len, text.splitlines())) < 80
        for name in Summary.__dataclass_fields__:
            assert "_" not in name or name not in text


def test_old_numbers_are_no_running_server(runs: Path) -> None:
    write(runs, written=stamp(NOW - timedelta(seconds=20)))
    assert look(runs, NOW).is_running
    last = NOW - timedelta(seconds=21)
    write(runs, written=stamp(last))
    found = look(runs, NOW)
    assert not found.is_running
    sentence = f"The server does not answer: its last numbers are from {local(last)}."
    assert found.text().splitlines()[0] == found.sentence == sentence
    table = rows(found.text())
    assert "Online now" not in table
    assert table["Online then"] == ["2 players"]


def test_a_stopped_server(runs: Path) -> None:
    write(runs, stopped=True, players_online=0, players_in_sessions=0, sessions=0)
    found = look(runs, NOW)
    assert not found.is_running
    assert found.text().splitlines()[0] == f"The server was stopped at {WRITTEN}."
    # Nobody is online after the stop, which says nothing about before.
    assert "Online" not in found.text()
    assert "In a match" not in found.text()
    assert rows(found.text())["The most at a time"] == ["3 players"]


def test_a_clock_that_was_set_back_is_no_error(runs: Path) -> None:
    ahead = NOW + timedelta(hours=1)
    write(runs, started=stamp(ahead), written=stamp(ahead))
    found = look(runs, NOW)
    assert found.is_running
    assert "clock" in found.text()
    write(runs, started=stamp(ahead))
    assert look(runs, NOW).sentence == f"The server has been running since {local(ahead)}."


def test_without_calls_there_are_no_times(runs: Path) -> None:
    write(runs, slowest_calls=(), call_ms_half=0.0, call_ms_95=0.0, call_ms_longest=0.0)
    text = shown(runs)
    assert "Half of the calls" not in text
    assert "No call" in text


def test_without_trouble_nobody_is_sent_to_the_log(runs: Path) -> None:
    write(runs, warnings=0, warnings_last_minute=0, errors=0, errors_last_minute=0)
    assert "acb logs" not in shown(runs)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "less than a minute"),
        (60, "1 minute"),
        (3600, "1 hour"),
        (7265, "2 hours 1 minute"),
        (86_400 * 3 + 7265, "3 days 2 hours"),
    ],
)
def test_how_long_it_runs(runs: Path, seconds: int, expected: str) -> None:
    write(runs, started=stamp(NOW - timedelta(seconds=seconds)), written=stamp(NOW))
    assert look(runs, NOW).sentence.endswith(f"({expected}).")


@pytest.mark.parametrize(
    ("milliseconds", "expected"),
    [
        (0.0, "0 milliseconds"),
        (0.04, "less than 0.1 milliseconds"),
        (1.0, "1 millisecond"),
        (1.04, "1 millisecond"),
        (2.26, "2.3 milliseconds"),
        (9.96, "10 milliseconds"),
        (999.4, "999 milliseconds"),
        (999.6, "1.0 seconds"),
        (15_250.0, "15.2 seconds"),
    ],
)
def test_a_time_in_words(runs: Path, milliseconds: float, expected: str) -> None:
    write(runs, loop_late_ms=milliseconds)
    assert rows(shown(runs))["The longest standstill"] == [expected]


# Which run


def test_no_run_at_all(runs: Path, tmp_path: Path) -> None:
    for folder in (runs, tmp_path / "missing"):
        with pytest.raises(NoNumbers, match=r"python -m acb serve"):
            look(folder, NOW)
    (runs / RUN).mkdir()
    (runs / "notes").mkdir()
    (runs / "notes" / STATUS_FILE).write_bytes(NUMBERS.encode())
    with pytest.raises(NoNumbers, match=f"{RUN}.*python -m acb logs"):
        look(runs, NOW)


def test_the_newest_run_with_numbers_is_shown(runs: Path) -> None:
    write(runs, OLD, stopped=True)
    write(runs, RUN, stopped=True)
    text = shown(runs)
    assert RUN in text
    assert OLD not in text
    (runs / NEWER).mkdir()  # a start that failed, or a server of an earlier version
    text = shown(runs)
    assert RUN in text
    assert f"newer run, {NEWER}, has no numbers" in text
    write(runs, RUN)
    assert NEWER not in shown(runs)


def test_a_run_that_still_writes_goes_before_a_newer_one(runs: Path) -> None:
    write(runs, OLD)
    path = write(runs, NEWER, stopped=True)
    assert look(runs, NOW).run == OLD
    write(runs, NEWER, written="2026-12-25T11:00:00.000Z")
    assert look(runs, NOW).run == OLD
    path.write_bytes(b"damaged")
    assert look(runs, NOW).run == OLD
    write(runs, NEWER)
    assert look(runs, NOW).run == NEWER


def test_an_old_run_from_a_wrong_clock_does_not_run(runs: Path) -> None:
    write(runs, OLD, written="2030-01-01T00:00:00.000Z")
    write(runs, RUN, stopped=True)
    assert look(runs, NOW).run == RUN


# What cannot be read


def changed(**changes: Any) -> bytes:
    content = json.loads(NUMBERS.encode())
    return json.dumps(content | changes).encode()


def without(name: str) -> bytes:
    content = json.loads(NUMBERS.encode())
    del content[name]
    return json.dumps(content).encode()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"{",
        b"[]",
        b"null",
        b"\xff\xfe",
        NUMBERS.encode() + b" " * 200_000,
        b"[" * 50_000,
        NUMBERS.encode().replace(b"LinkAccount", "Link\u009bAccount".encode()),
        without("calls"),
        without("version"),
        without("slowest_calls"),
        changed(version=0),
        changed(version=True),
        changed(version="1"),
        changed(calls=-1),
        changed(calls=1.5),
        changed(calls=True),
        changed(calls=None),
        changed(stopped=0),
        changed(call_ms_half="1"),
        changed(call_ms_half=float("nan")),
        changed(call_ms_half=float("inf")),
        changed(call_ms_half=10**400),
        changed(written="yesterday"),
        changed(written="2026-12-25T11:59:57"),
        changed(started="0001-01-01T00:00:00+14:00"),
        changed(slowest_calls={}),
        changed(slowest_calls=[1]),
        changed(slowest_calls=[{"kind": "Login", "count": 1}]),
        changed(slowest_calls=[{"kind": "\x1b[2J", "count": 1, "longest_ms": 1.0}]),
        changed(slowest_calls=[{"kind": "L" * 500, "count": 1, "longest_ms": 1.0}]),
    ],
)
def test_a_damaged_file(runs: Path, data: bytes) -> None:
    path = write(runs)
    path.write_bytes(data)
    with pytest.raises(NoNumbers) as found:
        look(runs, NOW)
    assert str(path) in str(found.value)
    assert "\n" not in str(found.value)


def test_a_whole_number_can_stand_for_a_time(runs: Path) -> None:
    write(runs).write_bytes(changed(loop_late_ms=16, new_in_a_later_server="x"))
    assert rows(shown(runs))["The longest standstill"] == ["16 milliseconds"]


def test_a_later_version_is_named(runs: Path) -> None:
    path = write(runs)
    path.write_bytes(b'{"version": 2}')
    with pytest.raises(NoNumbers, match="later version") as found:
        look(runs, NOW)
    assert str(path) in str(found.value)


@pytest.mark.parametrize("refusals", [3, 1000])
def test_a_file_that_is_just_replaced_is_tried_again(
    runs: Path, monkeypatch: pytest.MonkeyPatch, refusals: int
) -> None:
    def opened(path: Path) -> io.BufferedReader:
        nonlocal refusals
        refusals -= 1
        if refusals >= 0:
            raise PermissionError(13, "Permission denied", str(path))
        return original(path)

    original = status.opened
    path = write(runs)
    monkeypatch.setattr(status, "opened", opened)
    if refusals < 10:
        assert look(runs, NOW).is_running
        return
    with pytest.raises(NoNumbers, match="Permission denied") as found:
        look(runs, NOW)
    assert str(path) in str(found.value)


# Following


def followed(
    runs: Path, *steps: Callable[[], object], out: io.StringIO | None = None
) -> tuple[bool, str]:
    left = list(steps)

    def wait() -> None:
        if not left:
            raise KeyboardInterrupt
        left.pop(0)()

    out = out or io.StringIO()
    running = follow(runs, out, wait=wait, clock=lambda: NOW)
    assert not left
    return running, out.getvalue()


def test_follow_ends_with_ctrl_c(runs: Path) -> None:
    write(runs)
    running, text = followed(runs, lambda: write(runs, players_online=7))
    assert running
    assert text.index("2 players\n") < text.index("7 players\n")
    assert text.count("Ctrl-C") == 2
    assert "\x1b" not in text  # which is for a window only


def test_follow_waits_for_a_server(runs: Path) -> None:
    running, text = followed(runs, lambda: write(runs), lambda: write(runs, stopped=True))
    assert not running
    assert text.index("python -m acb serve") < text.index("has been running")
    assert text.index("has been running") < text.index("was stopped at")


def test_ctrl_c_also_ends_it_while_it_reads(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def opened(path: Path) -> io.BufferedReader:
        raise KeyboardInterrupt

    write(runs)
    monkeypatch.setattr(status, "opened", opened)
    assert followed(runs) == (False, "")


class Window(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize("can_clear", [True, False])
def test_a_window_is_drawn_anew(
    runs: Path, monkeypatch: pytest.MonkeyPatch, can_clear: bool
) -> None:
    monkeypatch.setattr(status, "_takes_escapes", lambda out: can_clear)
    write(runs)
    _, text = followed(runs, lambda: None, out=Window())
    assert text.startswith("\x1b[2J\x1b[H") is can_clear
    assert text.count("\x1b[H\x1b[J") == can_clear
    assert text.count("has been running") == 2


def test_an_output_that_nobody_reads_ends_it(runs: Path) -> None:
    class Closed(io.StringIO):
        def write(self, text: str) -> int:
            raise BrokenPipeError(32, "Broken pipe")

    write(runs)
    with pytest.raises(OutputClosed):
        followed(runs, out=Closed())


# The command


def run_main(tmp_path: Path, *options: str) -> int:
    (tmp_path / "acb.toml").touch()
    with pytest.raises(SystemExit) as ended:
        main(["status", "--config", str(tmp_path / "acb.toml"), *options])
    assert isinstance(ended.value.code, int)
    return ended.value.code


def fresh() -> dict[str, str]:
    now = datetime.now(UTC)
    return {"started": stamp(now), "written": stamp(now)}


def test_the_command(runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(runs, **fresh())
    assert run_main(tmp_path) == 0
    assert "Online now" in capsys.readouterr().out
    write(runs, stopped=True)
    assert run_main(tmp_path) == 1
    assert "was stopped at" in capsys.readouterr().out


def test_check_prints_one_line(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def line() -> str:
        told = capsys.readouterr()
        [only] = (told.out + told.err).splitlines()
        return only

    assert run_main(tmp_path, "--check") == 1
    assert "python -m acb serve" in line()
    write(runs)
    assert run_main(tmp_path, "--check") == 1
    assert "does not answer" in line()
    write(runs, stopped=True)
    assert run_main(tmp_path, "--check") == 1
    assert "was stopped at" in line()
    write(runs, **fresh())
    assert run_main(tmp_path, "--check") == 0
    assert "has been running since" in line()


def test_json_is_the_file(runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(runs, **fresh())
    assert run_main(tmp_path, "--json") == 0
    assert capsys.readouterr().out == path.read_text(encoding="ascii")
    path = write(runs, stopped=True)
    assert run_main(tmp_path, "--json") == 1
    assert capsys.readouterr().out == path.read_text(encoding="ascii")
    path.write_bytes(b"damaged")
    assert run_main(tmp_path, "--json") == 1
    told = capsys.readouterr()
    assert told.out == ""
    assert told.err.startswith("error: ")


def test_what_makes_no_sense_together_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for options in (["--check", "--follow"], ["--json", "--follow"], ["--json", "--check"]):
        assert run_main(tmp_path, *options) == 2
    assert capsys.readouterr().out == ""


def test_settings_that_cannot_be_read_are_told(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as ended:
        main(["status", "--check", "--config", str(tmp_path / "missing.toml")])
    assert ended.value.code == 1
    assert capsys.readouterr().err.startswith("error: ")


@pytest.mark.parametrize("options", [(), ("--check",), ("--follow",)])
def test_a_reader_that_is_gone_leaves_no_trace(
    runs: Path, tmp_path: Path, options: tuple[str, ...]
) -> None:
    write(runs, stopped=True)
    (tmp_path / "acb.toml").touch()
    program = [sys.executable, "-m", "acb", "status", "--config", str(tmp_path / "acb.toml")]
    reading, writing = os.pipe()
    os.close(reading)
    try:
        ended = subprocess.run(
            [*program, *options], stdout=writing, stderr=subprocess.PIPE, timeout=30, check=False
        )
    finally:
        os.close(writing)
    assert ended.stderr == b""
    assert ended.returncode == 1
