"""The traffic log: every datagram in both directions, as `read_capture` reads it.

It holds login tickets and passwords, so it is never shared.
"""

import struct
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from acb.capture.files import MAGIC, Direction
from acb.log import EventLog

_log = EventLog("server")


class TrafficLog:
    """Writes one `.acbcap` file. Safe from any thread."""

    def __init__(self, path: Path) -> None:
        """Starts a new file. It never replaces one."""
        self._lock = threading.Lock()
        self._file: BinaryIO | None = path.open("xb")
        self._file.write(MAGIC)
        self._file.flush()

    def record(self, inbound: bool, address: tuple[str, int], data: bytes) -> None:
        """Adds a datagram from or to `address`. A failure ends the log, and never raises."""
        direction = Direction.INBOUND if inbound else Direction.OUTBOUND
        peer = f"{address[0]}:{address[1]}".encode("latin-1")
        with self._lock:
            if self._file is None:
                return
            head = struct.pack("<QBI", time.time_ns(), direction, len(peer))
            try:
                self._file.write(head + peer + struct.pack("<I", len(data)) + data)
                # Each record at once: the file matters most when the server has died.
                self._file.flush()
            except OSError as error:
                # Anything written after half a record could not be read.
                _log.warning(
                    "traffic.stopped", "the traffic log stopped: {reason}", reason=str(error)
                )
                self._close()

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        if self._file is not None:
            # Closing flushes, which fails again on a full disk but still closes.
            with suppress(OSError):
                self._file.close()
            self._file = None
