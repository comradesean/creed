"""The logs of a run: the event log, the run's folder and the traffic log."""

import logging
import re
import threading
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest

from acb.capture import (
    Direction,
    RunFolder,
    TrafficLog,
    read_capture,
    start_event_log,
    stop_event_log,
)

NOW = datetime(2026, 12, 24, 18, 5, 9)
PEER = ("192.0.2.7", 3658)


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_event_log()


def events(folder: Path) -> list[str]:
    stop_event_log()
    return (folder / "events.log").read_text(encoding="utf-8").splitlines()


def test_control_characters_in_a_name_are_escaped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start_event_log(tmp_path, "INFO")
    logging.getLogger("acb.services").info("login of %s", "test\nplayer\x1b[2J\u20ac")
    [line] = events(tmp_path)
    assert line.endswith(r"INFO acb.services: login of test\nplayer\x1b[2J" + "\\u20ac")
    assert capsys.readouterr().err == line + "\n"


def test_the_level_is_the_consoles_and_the_file_gets_all(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start_event_log(tmp_path, "WARNING")
    logging.getLogger("acb.prudp").debug("small")
    logging.getLogger("acb.prudp").warning("large")
    assert [line.split(": ", 1)[1] for line in events(tmp_path)] == ["small", "large"]
    shown = capsys.readouterr().err
    assert "large" in shown
    assert "small" not in shown


def test_a_traceback_goes_to_the_file_only_and_cannot_pass_for_an_event(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start_event_log(tmp_path, "INFO")
    try:
        raise ValueError("first\nsecond")
    except ValueError:
        logging.getLogger("asyncio").exception("failed")
    lines = events(tmp_path)
    assert len(lines) > 3
    assert all(line.startswith("    ") for line in lines[1:])
    assert "Traceback" not in capsys.readouterr().err


def test_a_record_that_cannot_be_written_does_not_print_its_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start_event_log(tmp_path, "INFO")
    log = logging.getLogger("acb.services")
    log.info("%d", "testplayer1")
    log.info("%d", "testplayer2")
    shown = capsys.readouterr().err
    assert shown.count("the event log failed") == 1
    assert "testplayer" not in shown


def test_stopping_leaves_the_loggers_as_they_were(tmp_path: Path) -> None:
    logger = logging.getLogger("acb")
    before = (list(logger.handlers), logger.level, logger.propagate)
    start_event_log(tmp_path, "INFO")
    start_event_log(tmp_path, "INFO")  # in place of the first
    assert len(logger.handlers) == len(before[0]) + 2
    stop_event_log()
    stop_event_log()
    assert (list(logger.handlers), logger.level, logger.propagate) == before


def test_a_run_folder_is_named_by_its_start(tmp_path: Path) -> None:
    run = RunFolder.create(tmp_path / "runs", NOW)
    assert run.path == tmp_path / "runs" / "2026-12-24-18-05-09"
    assert run.path.is_dir()


def test_a_second_run_in_the_same_second_gets_its_own_folder(tmp_path: Path) -> None:
    paths = [RunFolder.create(tmp_path, NOW).path for _ in range(3)]
    assert [path.name for path in paths] == [
        "2026-12-24-18-05-09",
        "2026-12-24-18-05-09-2",
        "2026-12-24-18-05-09-3",
    ]


def test_a_traffic_log_written_from_two_threads_reads_back(tmp_path: Path) -> None:
    path = tmp_path / "traffic.acbcap"
    traffic = TrafficLog(path)
    count = 500

    def record(inbound: bool) -> None:
        for number in range(count):
            traffic.record(inbound, PEER, number.to_bytes(2, "little") * 100)

    threads = [threading.Thread(target=record, args=(inbound,)) for inbound in (True, False)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    traffic.close()

    file = read_capture(path)
    assert file.problem is None
    for direction in Direction:
        records = [record for record in file.records if record.direction is direction]
        assert [record.data for record in records] == [
            number.to_bytes(2, "little") * 100 for number in range(count)
        ]
        assert {record.peer for record in records} == {"192.0.2.7:3658"}
    assert all(re.fullmatch(r"\d{19}", str(record.time_ns)) for record in file.records)


def test_every_datagram_is_on_disk_before_the_next(tmp_path: Path) -> None:
    path = tmp_path / "traffic.acbcap"
    traffic = TrafficLog(path)
    assert read_capture(path).problem is None
    traffic.record(True, PEER, b"abc")
    file = read_capture(path)  # still open, as after a crash
    assert file.problem is None
    assert [record.data for record in file.records] == [b"abc"]
    traffic.close()


def test_a_closed_traffic_log_takes_no_more(tmp_path: Path) -> None:
    path = tmp_path / "traffic.acbcap"
    traffic = TrafficLog(path)
    traffic.close()
    traffic.record(True, PEER, b"abc")
    traffic.close()
    assert read_capture(path).records == []


def test_a_traffic_log_never_overwrites_a_file(tmp_path: Path) -> None:
    path = tmp_path / "traffic.acbcap"
    path.write_bytes(b"kept")
    with pytest.raises(FileExistsError):
        TrafficLog(path)
    assert path.read_bytes() == b"kept"


def test_a_failed_write_ends_the_log_and_says_so_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Full:
        def write(self, data: bytes) -> int:
            raise OSError("no space left")

        def close(self) -> None:
            pass

    traffic = TrafficLog(tmp_path / "traffic.acbcap")
    traffic._file.close()  # type: ignore[union-attr]
    traffic._file = Full()  # type: ignore[assignment]
    traffic.record(True, PEER, b"testplayer1")
    traffic.record(True, PEER, b"testplayer1")
    [record] = caplog.records
    assert record.name == "acb.capture"
    assert "no space left" in record.getMessage()
    assert "testplayer1" not in record.getMessage()
    traffic.close()
