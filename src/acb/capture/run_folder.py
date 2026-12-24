"""One folder per run of the server, named by its start time, for that run's logs."""

from dataclasses import dataclass
from datetime import datetime
from itertools import count
from pathlib import Path


@dataclass(frozen=True)
class RunFolder:
    path: Path

    @classmethod
    def create(cls, runs: Path, now: datetime) -> "RunFolder":
        """Makes this run's folder in `runs`."""
        runs.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%Y-%m-%d-%H-%M-%S")
        path = runs / stamp
        for number in count(2):
            try:
                path.mkdir()
                break
            except FileExistsError:
                path = runs / f"{stamp}-{number}"
        return cls(path)
