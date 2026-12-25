"""The folder of a run and its traffic log."""

import re
import threading
from datetime import datetime
from pathlib import Path

import pytest
from server_log import caught

from acb.capture import Direction, RunFolder, TrafficLog, read_capture

NOW = datetime(2026, 12, 24, 18, 5, 9)
PEER = ("192.0.2.7", 3658)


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
    [event] = caught(caplog, "traffic.stopped")
    assert (record.name, record.levelname) == ("acb.server", "WARNING")
    assert event.fields["reason"] == "no space left"
    assert "no space left" in str(event)
    assert "testplayer1" not in caplog.text + repr(event)
    traffic.close()
