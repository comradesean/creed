"""The viewer: it shows what the console showed, misses nothing, and is in nobody's way."""

import io
import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from acb.__main__ import main
from acb.log import Event, Filter, NothingToShow, OutputClosed, Who, as_json, clean_up, show, viewer
from acb.log.writer import ConsoleSink, FileSink

OLD, RUN, NEWER, NEWEST = (f"2026-12-{day}-10-00-00" for day in (23, 24, 25, 26))
LONG = 30.0

HOST = Who(4, "192.0.2.1:3074", "testplayer1", 65536)
GUEST = Who(5, "192.0.2.2:3074", "testplayer2", 65537)


def record(
    name: str = "call.answered",
    text: str = "",
    who: Who | None = None,
    level: int = logging.INFO,
    area: str = "call",
    **fields: Any,
) -> logging.LogRecord:
    kept = {key: tuple(v) if isinstance(v, list) else v for key, v in fields.items()}
    return logging.makeLogRecord(
        {
            "name": f"acb.{area}",
            "levelno": level,
            "levelname": logging.getLevelName(level),
            "msg": Event(name, text or name, who, kept),
        }
    )


def numbered(*numbers: int) -> list[logging.LogRecord]:
    return [record(text="call {number}", number=number) for number in numbers]


#: With this limit each part holds one of the events of `numbered`.
ONE_EACH = 5 * 150


class Watched(io.StringIO):
    """An output that calls `then` after each line."""

    def __init__(self, then: Callable[[str], None] = lambda line: None) -> None:
        super().__init__()
        self.then = then

    def write(self, text: str) -> int:
        size = super().write(text)
        self.then(text)
        return size


class View:
    """What the viewer showed and told. A step is done each time it waits, and then it is
    ended with Ctrl-C."""

    def __init__(self, runs: Path) -> None:
        self.runs = runs
        self.out = Watched()
        self.told: list[str] = []

    def show(
        self,
        run: str = "",
        *steps: Callable[[], object],
        follow: bool = False,
        running: str = "",
        **wanted: Any,
    ) -> list[str]:
        left = list(steps)

        def wait() -> None:
            if not left:
                raise KeyboardInterrupt
            left.pop(0)()

        follow = follow or bool(steps)
        show(
            *(self.runs, run, Filter(**wanted), self.out, self.told.append),
            follow=follow,
            running=running,
            wait=wait,
        )
        assert not left
        return self.texts()

    def texts(self) -> list[str]:
        """The lines without time, level, area and who."""
        return [line.split("  ")[-1].strip() for line in self.out.getvalue().splitlines()]

    def numbers(self) -> list[int]:
        return [int(text.removeprefix("call ")) for text in self.texts()]


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    folder = tmp_path / "runs"
    (folder / RUN).mkdir(parents=True)
    return folder


@pytest.fixture
def view(runs: Path) -> View:
    return View(runs)


def write(folder: Path, records: list[logging.LogRecord], limit: int = 10**8) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    sink = FileSink(folder, limit)
    sink.write(records)
    sink.close()


def names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


# What is shown


def test_a_line_equals_that_of_the_console(runs: Path, view: View, tmp_path: Path) -> None:
    records = [
        record("server.started", "ready", area="server"),
        record("a.b", "text \x1b[2J\n\u202e{x}", HOST, logging.WARNING, x="\r\ud800\u00e4"),
        record("a.b", "left by {who_left}", principal=65536, who_left=[1, 2]),
        record("a.b", "{x}", Who(1, "", 'a "b\n', 1), x=float("nan")),
    ]
    write(runs / RUN, records)
    view.show()
    shown = tmp_path / "console"
    fd = os.open(shown, os.O_WRONLY | os.O_CREAT)
    console = ConsoleSink(fd)
    os.close(fd)
    console.write(records)
    console.close()
    # The console writes line ends itself.
    assert view.out.getvalue() == shown.read_bytes().decode("ascii").replace("\r\n", "\n")
    assert view.told == []


def test_all_parts_are_shown_in_order(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(*range(8, 23)), ONE_EACH)
    assert len(names(runs / RUN)) == 5 and "events.15.jsonl" in names(runs / RUN)
    view.show()
    assert view.numbers() == [18, 19, 20, 21, 22]
    assert view.told == []  # it began with a later part, which is usual


def test_a_part_that_is_missing_in_between_is_told(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(1, 2, 3, 4), ONE_EACH)
    (runs / RUN / "events.2.jsonl").unlink()
    view.show()
    assert view.numbers() == [1, 3, 4]
    assert view.told == ["events are missing here: a part of the log had been deleted"]


# Which run


def test_the_newest_run_is_shown_unless_one_is_named(runs: Path, view: View) -> None:
    write(runs / OLD, numbered(1))
    write(runs / RUN, numbered(2))
    write(runs / f"{RUN}-2", numbered(3))
    write(runs / f"{RUN}-10", numbered(4))
    write(runs / "photos", numbered(5))
    assert view.show() == ["call 4"]
    assert view.show(OLD) == ["call 4", "call 1"]
    assert view.show("photos")[-1] == "call 5"


@pytest.mark.parametrize(
    "run", ["..", ".", "../outside", f"../runs/{RUN}", f"{RUN}/", f"./{RUN}", "{}", "no-such", "\0"]
)
def test_only_the_name_of_a_run_is_taken(runs: Path, view: View, tmp_path: Path, run: str) -> None:
    write(runs / RUN, numbered(1))
    for folder in (tmp_path, tmp_path / "outside"):
        write(folder, numbered(2))
    for name in {run, run.replace("/", "\\"), run.format(runs / RUN)} - {"{}"}:
        with pytest.raises(NothingToShow, match="no run named"):
            view.show(name)
    assert view.texts() == []


def test_a_run_that_is_a_link_is_refused(runs: Path, view: View, tmp_path: Path) -> None:
    write(tmp_path / "outside", numbered(1))
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(tmp_path / "outside"), str(runs / NEWER))
    else:
        (runs / NEWER).symlink_to(tmp_path / "outside")
    write(runs / RUN, numbered(2))
    with pytest.raises(NothingToShow):
        view.show(NEWER)
    assert view.show() == ["call 2"]


def test_the_run_of_the_server_that_runs_comes_before_a_failed_start(
    runs: Path, view: View
) -> None:
    write(runs / RUN, numbered(1))
    write(runs / NEWER, numbered(2))
    assert view.show(running=RUN) == ["call 1"]
    [told] = view.told
    assert f"--run {NEWER}" in told
    assert view.show(NEWER, running=RUN)[-1] == "call 2"


def test_following_goes_on_from_the_server_that_runs_to_the_next_start(
    runs: Path, view: View
) -> None:
    write(runs / RUN, numbered(1))
    write(runs / NEWER, numbered(2))
    view.show("", lambda: None, lambda: write(runs / NEWEST, numbered(3)), running=RUN)
    assert view.texts() == ["call 1", "call 3"]
    assert view.told[1:] == [f"a newer run has started: {NEWEST}"]


def test_it_says_so_if_nothing_is_what_was_asked_for(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(1))
    assert view.show(player="testplayer9") == []
    assert view.told == [f"nothing in the run {RUN} is what was asked for"]


@pytest.mark.parametrize("follow", [False, True])
def test_no_run_at_all(tmp_path: Path, runs: Path, follow: bool) -> None:
    (runs / RUN).rmdir()
    for folder in (runs, tmp_path / "missing"):
        with pytest.raises(NothingToShow, match="there is no run in"):
            View(folder).show(follow=follow)


def test_a_run_without_events(runs: Path, view: View) -> None:
    with pytest.raises(NothingToShow, match=f"{RUN} has no events"):
        view.show()
    (runs / RUN / "events.jsonl").write_bytes(b"damaged\n")
    with pytest.raises(NothingToShow, match=f"{RUN} has no events"):
        view.show()
    assert view.told == ["1 damaged line was skipped"]


@pytest.mark.parametrize("follow", [False, True])
def test_an_older_log_is_plain_text(runs: Path, view: View, follow: bool) -> None:
    (runs / RUN / "events.log").write_text("secret", encoding="utf-8")
    with pytest.raises(NothingToShow) as caught:
        view.show(follow=follow)
    assert "plain text" in str(caught.value)
    assert str(runs / RUN / "events.log") in str(caught.value)
    assert view.texts() == []


# The filters


MATCH = [
    record("server.started", area="server"),
    record("session.created", principal=65536, session=1, area="matchmaking"),
    record("player.signed_in", "in 1", HOST, area="player"),
    record("player.signed_in", "in 2", GUEST, area="player"),
    record("session.created", "made", principal=65536, session=2, area="matchmaking"),
    record("session.updated", "up", None, logging.DEBUG, "matchmaking", principal=65537, session=2),
    record("call.refused", "refused", GUEST, logging.WARNING, session=11),
    record("sessions.other", "other", GUEST, logging.ERROR, "server"),
    record("player.offline", "off", HOST, area="player", ended=[2, 7], left=[]),
    record("player.offline", "gone", GUEST, area="player", ended=[], left=[12]),
]


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        ({}, 10),
        ({"player": "TestPlayer1"}, ["in 1", "made", "off"]),
        ({"player": "testplayer2"}, ["in 2", "up", "refused", "other", "gone"]),
        ({"player": "65536"}, ["session.created", "in 1", "made", "off"]),
        ({"player": "testplayer"}, []),
        ({"player": "192.0.2.1:3074"}, []),
        ({"connection": 4}, ["in 1", "off"]),
        ({"connection": 0}, []),
        ({"session": 1}, ["session.created"]),
        ({"session": 2}, ["made", "up", "off"]),
        ({"session": 7}, ["off"]),
        ({"session": 12}, ["gone"]),
        ({"areas": ("server",)}, ["server.started", "other"]),
        ({"areas": ("server", "call")}, ["server.started", "refused", "other"]),
        ({"events": ("session",)}, ["session.created", "made", "up"]),
        ({"events": ("session.updated", "call")}, ["up", "refused"]),
        ({"events": ("session.up",)}, []),
        ({"level": logging.INFO}, 9),
        ({"level": logging.WARNING}, ["refused", "other"]),
        ({"level": logging.ERROR}, ["other"]),
        ({"player": "testplayer1", "session": 2}, ["made", "off"]),
        ({"player": "testplayer1", "events": ("session",), "level": logging.INFO}, ["made"]),
        ({"session": 2, "areas": ("matchmaking",), "level": logging.INFO}, ["made"]),
    ],
)
def test_filters(runs: Path, view: View, wanted: dict[str, Any], expected: Any) -> None:
    write(runs / RUN, MATCH)
    shown = view.show(**wanted)
    assert (len(shown) if isinstance(expected, int) else shown) == expected


def entry(**changes: object) -> bytes:
    usual = {"time": "2026-12-24T10:00:00.000Z", "level": "INFO", "area": "call"}
    return json.dumps({**usual, "event": "a.b", "text": "fine", **changes}).encode() + b"\n"


def test_a_filter_takes_no_value_of_another_type(runs: Path, view: View) -> None:
    lines = [
        entry(connection=True, session=True, player=["x"], principal=True, ended=3, left="1"),
        entry(connection=1.0, session="1", player=1, principal=[1], left=[True, [1], {}]),
        entry(connection=None, session={}, player={}, principal="1", ended={"1": 1}),
    ]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    assert view.show(connection=1) == view.show(session=1) == []
    # A name that is a number is one all the same.
    assert len(view.show(player="1")) == 1
    assert not any("damaged" in told for told in view.told)


def mentions(**fields: object) -> bytes:
    """An event of another player."""
    return entry(player="testplayer2", principal=65537, **fields)


@pytest.mark.parametrize("player", ["65536", "TestPlayer1"])
def test_a_player_is_found_where_another_acts(runs: Path, view: View, player: str) -> None:
    lists = [
        mentions(text=name, **{name: [65539, 65536]})
        for name in ("principals", "introduced", "unreachable", "offline")
    ]
    fields = [
        mentions(text=name, **{name: 65536})
        for name in ("previous", "source", "signed_in_as", "claimed", "ticket_for", "taken_for")
    ]
    others = [
        mentions(offline=65536),  # a count
        mentions(ended=[65536], left=[65536], session=65536, size=65536),
        mentions(principals=[65539, 655360, True, "65536", [65536]], previous=None, source=[65536]),
        mentions(principals=65536, introduced={"65536": 65536}),
        entry(address="65536"),
    ]
    known = entry(player="testplayer1", principal=65536, text="known")
    lines = [known, *others, *lists, *others, *fields, entry(principals=[65536], text="nobody's")]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    named = [json.loads(line)["text"] for line in (*lists, *fields)]
    assert view.show(player=player) == ["known", *named, "nobody's"]


def test_a_principal_is_not_known_before_its_name(runs: Path, view: View) -> None:
    known = entry(player="testplayer1", principal=65536, text="known")
    lines = [mentions(principals=[65536]), known, mentions(principals=[65536])]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    assert view.show(player="testplayer1") == ["known", "fine"]


def test_a_principal_that_another_took_has_two_names(runs: Path, view: View) -> None:
    lines = [
        entry(player="testplayer1", principal=65536, text="own"),
        entry(player="testplayer2", principal=65536, text="taken"),
    ]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    assert view.show(player="testplayer1") == ["own", "taken"]


def test_an_unknown_level_is_not_hidden(runs: Path, view: View) -> None:
    levels = ["CRITICAL", "INFO", "Level 5", "ERROR"]
    lines = [entry(level=level, text=level) for level in levels]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    assert view.show(level=logging.ERROR) == ["CRITICAL", "Level 5", "ERROR"]


# Damaged lines


BAD = [
    b"",
    b"\0" * 50,
    b'{"time": "2026-12-24T10:00:0',
    b"\xff\xfe",
    b"\xef\xbb\xbf" + entry()[:-1],
    entry()[:-1].decode().encode("utf-16-le"),
    b"null",
    b"17",
    b'"text"',
    b"[1, 2]",
    b"{}",
    b"[" * 100_000,
    b'{"a": ' * 100_000,
    b"9" * 5_000,
    entry(time="yesterday")[:-1],
    entry(time="0001-01-01T00:00:00+14:00")[:-1],
    entry(time="9999-12-31T23:59:59-14:00")[:-1],
    entry(time=5)[:-1],
    entry(text=None)[:-1],
    entry(level=20)[:-1],
    entry(area=["call"])[:-1],
    entry(event={})[:-1],
]


@pytest.mark.parametrize(
    "wanted", [{}, {"player": "fine", "session": 1}, {"events": ("a",), "connection": 1}]
)
def test_damaged_lines_are_counted_and_skipped(
    runs: Path, view: View, wanted: dict[str, Any]
) -> None:
    good = entry(player="fine", session=1, connection=1)
    data = b"".join(good + line + b"\n" for line in BAD)
    (runs / RUN / "events.jsonl").write_bytes(data + good + b'{"time": "20')
    count = data.count(b"\n") // 2
    assert view.show(**wanted) == ["fine"] * (count + 1)
    assert view.told == [f"{count + 1} damaged lines were skipped"]


def test_a_last_line_that_lacks_only_its_end_is_shown(runs: Path, view: View) -> None:
    (runs / RUN / "events.jsonl").write_bytes(entry()[:-1])
    assert view.show() == ["fine"]
    assert view.told == []


def test_whatever_a_line_holds_is_escaped(runs: Path, view: View) -> None:
    evil = "\x1b[2J\r\n\u2028\x9b\ud800"
    lines = [
        entry(text=evil, level=evil, area=evil, event=evil, player=evil, connection=evil),
        entry(player={evil: [evil]}, connection=[evil]),
        entry(principal={evil: evil}, address=evil),
        entry(address=[evil]),
    ]
    (runs / RUN / "events.jsonl").write_bytes(b"".join(lines))
    view.show()
    shown = view.out.getvalue()
    assert shown.count("\n") == len(lines) == len(shown.splitlines())
    assert shown.isascii() and shown.replace("\n", "").isprintable()
    assert view.told == []


# Following


def test_new_events_are_shown_across_parts(runs: Path, view: View) -> None:
    sink = FileSink(runs / RUN, ONE_EACH)
    sink.write(numbered(0, 1))
    steps = [
        lambda: sink.write(numbered(2)),
        lambda: None,
        lambda: sink.write(numbered(3, 4, 5)),
        lambda: sink.write(numbered(*range(6, 11))),  # as many as there can be
    ]
    view.show("", *steps)
    sink.close()
    assert view.numbers() == list(range(11))
    assert view.told == []


def test_a_line_is_shown_once_it_is_whole(runs: Path, view: View) -> None:
    data = entry(text="first") + entry(text="second")
    path = runs / RUN / "events.jsonl"
    seen = []

    def add(piece: bytes) -> None:
        seen.append(view.texts())
        with open(path, "ab") as file:
            file.write(piece)

    add(data[:10])
    cuts = [data[10:50], data[50:-20], data[-20:-1], data[-1:]]
    view.show("", *(lambda piece=piece: add(piece) for piece in cuts))
    assert seen[1:] == [[], [], ["first"], ["first"]]
    assert view.texts() == ["first", "second"]
    assert view.told == [f"the run {RUN} has no events yet"]


def test_a_line_that_was_cut_off_does_not_spoil_the_next(runs: Path, view: View) -> None:
    folder = runs / RUN
    (folder / "events.jsonl").write_bytes(entry()[:40])
    # The writer ends the line first. In the second part, nobody does.
    view.show(
        "",
        lambda: write(folder, numbered(1)),
        lambda: (folder / "events.2.jsonl").write_bytes(entry()[:40]),
        lambda: (folder / "events.3.jsonl").write_bytes(entry()),
    )
    assert view.texts() == ["call 1", "fine"]
    assert view.told[1:] == ["2 damaged lines were skipped"]


def test_nothing_is_missed_while_it_is_behind(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For each line shown the server writes three more parts, so most are deleted before they
    are read."""
    monkeypatch.setattr(viewer, "_LOOK", 0.0)
    sink = FileSink(runs / RUN, ONE_EACH)
    sink.write(numbered(0))
    written = iter(range(1, 61))

    def more(line: str) -> None:
        for _, number in zip(range(3), written, strict=False):
            sink.write(numbered(number))
        # What is read holds up no deletion.
        assert len(names(runs / RUN)) <= 5

    view.out.then = more
    view.show(follow=True)
    sink.close()
    assert view.numbers() == list(range(61))
    assert view.told == []


def test_what_was_deleted_before_it_was_seen_is_told(runs: Path, view: View) -> None:
    sink = FileSink(runs / RUN, ONE_EACH)
    sink.write(numbered(0))
    view.show("", lambda: sink.write(numbered(*range(1, 10))))
    sink.close()
    assert view.numbers() == [0, 5, 6, 7, 8, 9]
    assert view.told == ["events are missing here: 4 parts of the log had been deleted"]


def test_the_missing_start_of_a_newer_run_is_told(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(0))
    view.show("", lambda: write(runs / NEWER, numbered(*range(1, 9)), ONE_EACH))
    assert view.numbers() == [0, 4, 5, 6, 7, 8]
    assert view.told == [
        f"a newer run has started: {NEWER}",
        "events are missing here: 3 parts of the log had been deleted",
    ]


def test_the_missing_start_of_a_run_seen_empty_is_told(runs: Path, view: View) -> None:
    view.show(RUN, lambda: write(runs / RUN, numbered(*range(1, 7)), ONE_EACH))
    assert view.numbers() == [2, 3, 4, 5, 6]
    assert view.told == [
        f"the run {RUN} has no events yet",
        "events are missing here: a part of the log had been deleted",
    ]


@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError])
def test_a_part_deleted_while_it_is_opened_is_passed_over(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch, error: type[OSError]
) -> None:
    """Windows refuses to open a file that is being deleted."""
    write(runs / RUN, numbered(1, 2, 3), ONE_EACH)
    really = viewer.opened

    def opened(path: Path) -> io.BufferedReader:
        if path.name == "events.2.jsonl":
            path.unlink(missing_ok=True)
            raise error(13, "refused", str(path))
        return really(path)

    monkeypatch.setattr(viewer, "opened", opened)
    view.show()
    assert view.numbers() == [1, 3]
    assert view.told == ["events are missing here: a part of the log had been deleted"]


def test_a_part_that_can_be_opened_a_moment_later_is_shown(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(runs / RUN, numbered(1, 2, 3), ONE_EACH)
    really = viewer.opened
    refusals = [1, 2]

    def opened(path: Path) -> io.BufferedReader:
        if path.name == "events.2.jsonl" and refusals:
            refusals.pop()
            raise PermissionError(13, "refused", str(path))
        return really(path)

    monkeypatch.setattr(viewer, "opened", opened)
    view.show()
    assert view.numbers() == [1, 2, 3]
    assert view.told == []


@pytest.mark.parametrize("follow", [False, True])
def test_a_part_that_stays_unreadable_is_an_error(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch, follow: bool
) -> None:
    write(runs / RUN, numbered(1, 2), ONE_EACH)
    asked = []

    def opened(path: Path) -> io.BufferedReader:
        asked.append(path)
        raise PermissionError(13, "refused", str(path))

    monkeypatch.setattr(viewer, "opened", opened)
    with pytest.raises(PermissionError):
        view.show(follow=follow)
    assert 1 < len(asked) < 10


class Refusing:
    """Refuses to list the folder of the run, as Windows does while it is being removed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path, refusals: int) -> None:
        self.asked = 0
        self._really = os.listdir
        self._folder = folder
        self._refusals = refusals
        monkeypatch.setattr(os, "listdir", self._listdir)

    def _listdir(self, path: Path) -> list[str]:
        if path == self._folder:
            self.asked += 1
            if self.asked <= self._refusals:
                raise PermissionError(13, "refused", str(path))
        return self._really(path)


def test_a_folder_that_can_be_listed_a_moment_later_is_shown(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(runs / RUN, numbered(1, 2), ONE_EACH)
    Refusing(monkeypatch, runs / RUN, 2)
    view.show()
    assert view.numbers() == [1, 2]
    assert view.told == []


def test_a_folder_that_is_gone_after_a_refusal_has_no_events(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(runs / RUN, numbered(1), ONE_EACH)
    really = os.listdir

    def listdir(path: Path) -> list[str]:
        if path == runs / RUN and path.exists():
            (path / "events.jsonl").unlink()
            path.rmdir()
            raise PermissionError(13, "refused", str(path))
        return really(path)

    monkeypatch.setattr(os, "listdir", listdir)
    with pytest.raises(NothingToShow, match="has no events"):
        view.show()


def test_a_part_is_passed_over_if_its_folder_goes_with_it(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both are refused: first to open the part, then to list the folder."""
    write(runs / RUN, numbered(1, 2, 3), ONE_EACH)
    really = viewer.opened
    folder: list[Refusing] = []

    def opened(path: Path) -> io.BufferedReader:
        if path.name == "events.2.jsonl":
            if not folder:
                path.unlink()
                folder.append(Refusing(monkeypatch, runs / RUN, 1))
            raise PermissionError(13, "refused", str(path))
        return really(path)

    monkeypatch.setattr(viewer, "opened", opened)
    view.show()
    assert view.numbers() == [1, 3]
    assert view.told == ["events are missing here: a part of the log had been deleted"]


@pytest.mark.parametrize("follow", [False, True])
def test_a_folder_that_stays_refused_is_an_error(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch, follow: bool
) -> None:
    write(runs / RUN, numbered(1), ONE_EACH)
    folder = Refusing(monkeypatch, runs / RUN, 1000)
    with pytest.raises(PermissionError):
        view.show(follow=follow)
    assert 1 < folder.asked < 10


class Buffered(io.StringIO):
    """An output of which only what was flushed can be seen."""

    seen = ""

    def flush(self) -> None:
        self.seen = self.getvalue()


def test_events_are_flushed_before_each_wait_and_message(runs: Path) -> None:
    out = Buffered()
    seen: list[tuple[str, int]] = []
    write(runs / RUN, numbered(1, 2, 3, 4), ONE_EACH)
    (runs / RUN / "events.2.jsonl").unlink()

    def tell(text: str) -> None:
        seen.append((text.split()[0], out.seen.count("\n")))

    def wait() -> None:
        seen.append(("wait", out.seen.count("\n")))
        if len(seen) > 2:
            raise KeyboardInterrupt
        with open(runs / RUN / "events.4.jsonl", "ab") as file:
            file.write(entry())

    show(runs, "", Filter(), out, tell, follow=True, wait=wait)
    assert seen == [("events", 1), ("wait", 3), ("wait", 4)]


def test_it_looks_four_times_a_second(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited: list[float] = []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        if len(waited) == 3:
            raise KeyboardInterrupt

    now = [100.0]
    looks: list[float] = []
    list_parts = viewer.parts_in

    def listed(folder: Path) -> list[tuple[int, Path]]:
        looks.append(now[0])
        return list_parts(folder)

    def pass_time(line: str) -> None:
        now[0] += 0.125

    clock = SimpleNamespace(sleep=sleep, monotonic=lambda: now[0])
    monkeypatch.setattr(viewer, "time", clock)
    monkeypatch.setattr(viewer, "parts_in", listed)
    write(runs / RUN, numbered(*range(8)))
    view.out.then = pass_time
    show(runs, "", Filter(), view.out, view.told.append, follow=True)
    assert waited == [0.25] * 3
    assert sorted(set(looks)) == [100.0, 100.25, 100.5, 100.75, 101.0]  # also while it reads


def test_a_part_that_the_list_missed_is_no_gap(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(runs / RUN, numbered(1, 2, 3), ONE_EACH)
    list_parts = viewer.parts_in
    asked = []

    def first_without_the_second(folder: Path) -> list[tuple[int, Path]]:
        asked.append(folder)
        found = list_parts(folder)
        return [part for part in found if part[0] != 2] if len(asked) == 1 else found

    monkeypatch.setattr(viewer, "parts_in", first_without_the_second)
    view.show()
    assert view.numbers() == [1, 2, 3]
    assert view.told == []


def test_what_is_written_right_after_a_read_is_not_missed(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The end of the part was read. Then it grows once more, and the next part begins."""
    monkeypatch.setattr(viewer, "_LOOK", 0.0)
    size = len(as_json(numbered(0)[0])) + 1
    sink = FileSink(runs / RUN, 5 * 2 * size)  # two events in each part
    sink.write(numbered(0))
    left = [numbered(1, 2), numbered(3, 4)]

    class Growing(io.BufferedReader):
        def readline(self, size: int | None = -1, /) -> bytes:
            line = super().readline(size)
            if not line and left:
                sink.write(left.pop(0))
            return line

    monkeypatch.setattr(viewer, "opened", lambda path: Growing(io.FileIO(path)))
    view.show("", *[lambda: None] * 3)
    sink.close()
    assert names(runs / RUN) == {"events.jsonl", "events.2.jsonl", "events.3.jsonl"}
    assert view.numbers() == [0, 1, 2, 3, 4]


def test_the_last_events_before_a_newer_run_are_not_missed(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They are written, and the server started anew, just before the look for a newer run."""
    write(runs / RUN, numbered(0))
    find_next = viewer._next
    asked = []

    def after_a_restart(where: Path, folder: Path) -> Path | None:
        asked.append(folder)
        if len(asked) == 2:
            write(runs / RUN, numbered(1))
            write(runs / NEWER, numbered(2))
        return find_next(where, folder)

    monkeypatch.setattr(viewer, "_next", after_a_restart)
    view.show("", lambda: None, lambda: None)
    assert view.numbers() == [0, 1, 2]


def test_a_server_that_writes_all_the_time(
    runs: Path, view: View, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(viewer, "_LOOK", 0.0)
    last = 3_000
    # The server may be some events ahead, but not so many that parts go before they are seen.
    ahead = threading.Semaphore(12)
    sink = FileSink(runs / RUN, 5 * 5 * 150)  # five or so in each part
    # Of a run without an event the viewer says so, which is right, but not what this is about.
    begun = threading.Event()

    def serve() -> None:
        for number in range(last + 1):
            if not ahead.acquire(timeout=LONG):
                return
            sink.write(numbered(number))
            begun.set()

    def shown(line: str) -> None:
        ahead.release()
        if line.endswith(f"call {last}\n"):
            raise KeyboardInterrupt

    view.out.then = shown
    server = threading.Thread(target=serve)
    server.start()
    assert begun.wait(LONG)
    show(runs, "", Filter(), view.out, view.told.append, follow=True, wait=lambda: None)
    server.join(LONG)
    sink.close()
    assert view.numbers() == list(range(last + 1))
    assert view.told == []


def test_a_newer_run_is_followed_after_the_rest_of_the_old_one(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(0))

    def restart() -> None:
        write(runs / RUN, numbered(1, 2))
        write(runs / NEWEST, numbered(4))
        write(runs / NEWER, numbered(3))
        write(runs / OLD, numbered(99))

    order: list[str] = []
    view.told = order
    view.out.then = lambda line: order.append(line[-7:-1])
    view.show("", restart, lambda: write(runs / NEWEST, numbered(5)))
    assert order == [
        *("call 0", "call 1", "call 2"),
        *(f"a newer run has started: {NEWER}", "call 3"),
        *(f"a newer run has started: {NEWEST}", "call 4", "call 5"),
    ]


def test_the_newer_run_may_have_no_file_yet(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(0))
    folder = runs / NEWER
    view.show("", folder.mkdir, lambda: None, lambda: write(folder, numbered(1)))
    assert view.numbers() == [0, 1]
    assert view.told == [
        f"a newer run has started: {NEWER}",
        f"the run {NEWER} has no events yet",
    ]


def test_a_named_run_is_not_left(runs: Path, view: View) -> None:
    write(runs / RUN, numbered(0))
    view.show(RUN, lambda: write(runs / NEWER, numbered(9)), lambda: write(runs / RUN, numbered(1)))
    assert view.numbers() == [0, 1]
    assert view.told == []


def test_the_next_run_gives_the_principals_to_others(runs: Path, view: View) -> None:
    def restart() -> None:
        made = record("session.created", "of another", principal=65536)
        write(runs / NEWER, [made, record("a.b", "in", Who(1, "", "testplayer1", 65540)), made])

    write(runs / RUN, [record("a.b", "first", HOST), record("a.b", "made", principal=65536)])
    assert view.show("", restart, player="testplayer1") == ["first", "made", "in"]


def test_cleaning_up_takes_a_run_that_is_read(
    runs: Path, view: View, caplog: pytest.LogCaptureFixture
) -> None:
    write(runs / RUN, numbered(*range(5)), ONE_EACH)
    (runs / NEWER).mkdir()

    def clean(line: str) -> None:
        if line.endswith("call 0\n"):
            assert clean_up(runs, 1, runs / NEWER) == 1

    view.out.then = clean
    view.show(RUN)
    assert view.numbers() == list(range(5))
    assert not (runs / RUN).exists()
    assert caplog.records == []


# The end


def test_a_pipe_that_nobody_reads_ends_it(runs: Path, view: View) -> None:
    def closed(line: str) -> None:
        raise BrokenPipeError(32, "closed")

    write(runs / RUN, numbered(1))
    view.out.then = closed
    with pytest.raises(OutputClosed):
        view.show()


def command(tmp_path: Path, *options: str) -> list[str]:
    (tmp_path / "acb.toml").touch()
    return [
        *(sys.executable, "-m", "acb", "logs"),
        "--config",
        str(tmp_path / "acb.toml"),
        *options,
    ]


@pytest.mark.parametrize("follow", [(), ("--follow",)])
def test_a_reader_that_goes_leaves_no_trace(
    runs: Path, tmp_path: Path, follow: tuple[str, ...]
) -> None:
    write(runs / RUN, numbered(*range(20_000)))
    with subprocess.Popen(
        command(tmp_path, *follow), stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as process:
        try:
            assert process.stdout is not None and process.stderr is not None
            assert process.stdout.readline().rstrip().endswith(b"call 0")
            process.stdout.close()
            assert process.wait(LONG) == 0
        finally:
            process.kill()
        assert process.stderr.read() == b""


def test_a_short_output_that_nobody_reads_leaves_no_trace(runs: Path, tmp_path: Path) -> None:
    write(runs / RUN, numbered(1))  # it all waits in the buffer until the end
    reading, writing = os.pipe()
    os.close(reading)
    try:
        ended = subprocess.run(
            command(tmp_path), stdout=writing, stderr=subprocess.PIPE, timeout=LONG, check=False
        )
    finally:
        os.close(writing)
    assert (ended.returncode, ended.stderr) == (0, b"")


@pytest.mark.parametrize("closed_at_start", [False, True])
def test_a_closed_error_output_alone_changes_nothing(
    runs: Path, tmp_path: Path, closed_at_start: bool
) -> None:
    write(runs / RUN, numbered(1))
    with open(runs / RUN / "events.jsonl", "ab") as file:
        file.write(b"damaged\n")
    # As `2>&-` starts it in a shell.
    program = "import sys; from acb.__main__ import main; "
    program += "sys.stderr = None; " if closed_at_start else ""
    program += "main(sys.argv[1:])"

    def run(*options: str) -> tuple[int, int]:
        arguments = [sys.executable, "-c", program, *command(tmp_path, *options)[3:]]
        reading, writing = os.pipe()
        os.close(reading)
        try:
            ended = subprocess.run(
                arguments, stdout=subprocess.PIPE, stderr=writing, timeout=LONG, check=False
            )
        finally:
            os.close(writing)
        return ended.returncode, ended.stdout.count(b"\n")

    assert run() == (0, 1)
    assert run("--run", "no-such") == (1, 0)


def run_main(tmp_path: Path, *options: str) -> None:
    main(command(tmp_path, *options)[3:])


def test_the_command(runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(runs / OLD, MATCH)
    write(runs / RUN, numbered(1))
    run_main(tmp_path)
    assert capsys.readouterr().out.endswith("call 1\n")
    options = ["--run", OLD, "--player", "TESTPLAYER1", "--session", "2", "--level", "info"]
    options += ["--event", "session", "--event", "player.offline"]
    run_main(tmp_path, *options, "--area", "player", "--area", "matchmaking")
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("  ")[-1].strip() for line in lines] == ["made", "off"]
    run_main(tmp_path, *options, "--connection", "4")
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_the_command_fails_with_a_sentence(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for options, sentence in (
        ([], f"error: the run {RUN} has no events"),
        (["--run", ".."], f"error: there is no run named .. in {runs}"),
    ):
        with pytest.raises(SystemExit) as ended:
            run_main(tmp_path, *options)
        assert ended.value.code == 1
        assert capsys.readouterr() == ("", f"{sentence}\n")
    for wrong in (["--run", ""], ["--player", ""], ["--level", "OFF"], ["--area", "x"]):
        with pytest.raises(SystemExit) as ended:
            run_main(tmp_path, *wrong)
        assert ended.value.code == 2
    assert capsys.readouterr().out == ""


def test_what_cannot_be_read_is_told_in_a_sentence(
    runs: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def refuse(path: Path) -> None:
        raise PermissionError(13, "Permission denied", str(path))

    write(runs / RUN, numbered(1))
    monkeypatch.setattr(viewer, "opened", refuse)
    with pytest.raises(SystemExit) as ended:
        run_main(tmp_path)
    assert ended.value.code == 1
    assert capsys.readouterr().err.startswith("error: [Errno 13] Permission denied")
