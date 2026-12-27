"""What the commands have in common."""

import argparse
from abc import ABC, abstractmethod
from typing import ClassVar

type Commands = argparse._SubParsersAction[argparse.ArgumentParser]


class Command(ABC):
    """One command of `python -m acb`, with its options and what it does."""

    name: ClassVar[str]

    @abstractmethod
    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        """Adds its parser. A command that reads the settings has `settings` as a parent, for the
        option `--config`."""

    def check_usage(
        self, parser: argparse.ArgumentParser, arguments: argparse.Namespace, unknown: list[str]
    ) -> None:
        """What argparse does not check itself, or not as it should. Ends the program if it is
        wrong. `unknown` are the arguments that no command takes."""
        if unknown:
            parser.error(f"unrecognized arguments: {' '.join(unknown)}")

    @abstractmethod
    def run(self, arguments: argparse.Namespace) -> None:
        """Ends the program with an exit status if it fails."""
