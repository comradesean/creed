"""A window that nobody reads cannot stop the server.

The server runs in a process of its own, and its console is a pipe that is read only after its end.
"""

import asyncio
import json
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

from acb.log import as_line
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.sim import LossyLink, ServerAddress, play_match, signed_in

ASSETS = Path(__file__).parents[2] / "runtime" / "assets"
LONG = 60.0
PIPE = 65_536  # the most that a pipe holds, on Linux. On Windows it is less.
CALLS = 1_000

#: It also notes each event on the thread that logs it, and so without the writer.
SERVER = """
import asyncio, json, logging, sys
from pathlib import Path
from acb.app import App
from acb.config import Config
from acb.log import Levels, LogSettings

folder, assets = map(Path, sys.argv[1:])
logged = []

class Note(logging.Handler):
    def emit(self, record):
        logged.append([record.msg.name, str(record.msg)])

async def main():
    everything = Levels(logging.DEBUG)
    config = Config(login_port=0, secure_port=0, http_port=0, assets=assets, runs=folder / "runs",
                    data=folder / "data", logging=LogSettings(console=everything, file=everything))
    async with App(config) as server:
        print(json.dumps([server.http_port, str(server.run_folder)]), flush=True)
        await asyncio.to_thread(sys.stdin.readline)

logging.getLogger("acb").addHandler(Note())
asyncio.run(main())
(folder / "logged.json").write_text(json.dumps(logged), encoding="utf-8")
"""


def test_a_window_that_nobody_reads_does_not_stop_a_match(tmp_path: Path) -> None:
    with subprocess.Popen(
        [sys.executable, "-c", SERVER, str(tmp_path), str(ASSETS)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as process:
        assert process.stdin and process.stdout and process.stderr
        try:
            http_port, run_folder = json.loads(first_line(process))
            lines = asyncio.run(play(ServerAddress("127.0.0.1", http_port)))
            stopped = time.monotonic()
            process.stdin.write("stop\n")
            process.stdin.flush()
            code = process.wait(LONG)
            took = time.monotonic() - stopped
        finally:
            process.kill()
        shown = process.stderr.read()

    assert lines[-1].startswith("simulated: testplayer1 and testplayer2 shared a match")
    assert code == 0
    assert took < 5

    found = entries_in(Path(run_folder))
    # The window was stuck before the match began, so the match cannot have waited for it.
    [begin] = [n for n, entry in enumerate(found) if entry["event"] == "session.created"]
    before = "".join(f"{as_line(entry)}\n" for entry in found[:begin])
    assert 0 < len(shown) <= PIPE < len(before)
    assert before.startswith(shown)

    logged = json.loads((tmp_path / "logged.json").read_text(encoding="utf-8"))
    written = Counter((entry["event"], entry["text"]) for entry in found)
    assert written == Counter((name, text) for name, text in logged)
    names = Counter(name for name, _ in logged)
    assert names["call.answered"] > CALLS
    assert names["session.ended"] == names["server.stopped"] == 1


def first_line(process: subprocess.Popen[str]) -> str:
    """The first line of its output. If none comes in time, the process ends, and with it the
    wait."""
    assert process.stdout
    limit = threading.Timer(LONG, process.kill)
    limit.start()
    try:
        line = process.stdout.readline()
    finally:
        limit.cancel()
    assert line, "the server did not start"
    return line


async def play(server: ServerAddress) -> list[str]:
    """Has the server log more than the pipe can hold, and then plays a match."""
    lines: list[str] = []

    def link() -> LossyLink:
        return LossyLink(0, 0, 0, seed=1)

    async with signed_in(server, link(), lines.append, "testplayer3") as player:
        for _ in range(CALLS):
            await player.ask(SetLocaleCode(locale_code="en-US"), SetLocaleCodeReply)
        await player.client.close()
    await play_match(server, (link(), link(), link()), lines.append)
    return lines


def entries_in(folder: Path) -> list[dict[str, Any]]:
    text = (folder / "events.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]
