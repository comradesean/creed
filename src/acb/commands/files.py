"""The commands that make files which the server needs: those of the overlay, a key, a database."""

import argparse
import sys
from pathlib import Path

from acb.commands.base import Command, Commands
from acb.config import ConfigError, load_config
from acb.import_go import ImportFailed, import_database
from acb.key_finder import KEY_NUMBER, find_psn_key
from acb.overlay import PackageError, extract_package, list_package, verify_package
from acb.overlay.build import BuildError, build
from acb.startup import content_folder


class PsnKey(Command):
    name = "psn-key"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        finder = commands.add_parser(
            self.name,
            parents=[settings],
            help="find the key that checks the PSN tickets of real PS3s, from two recorded tickets",
            description="Compute the public key that Sony signs this game's tickets with, and "
            "write it to psn_keys in the folder of server.data. It takes the recordings of two "
            "starts of the game on your own PS3, signed in to PSN. The key can check tickets, not "
            "make them. Exit 1 if no key is in place afterwards. This prints no name and no "
            "ticket.",
        )
        finder.add_argument(
            "--issuer",
            type=_key_number,
            metavar="NUMBER",
            help="take the tickets of this issuer only, in 8 hex digits, as this command lists "
            "them. Needed when the recordings hold more than one issuer, or more than one account",
        )
        finder.add_argument(
            "recordings",
            type=Path,
            nargs="+",
            metavar="RECORDING",
            help="a traffic.acbcap, which a run of the server has with traffic_log = true",
        )

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            config = load_config(arguments.config)
        except ConfigError as error:
            sys.exit(f"error: {error}")
        if not find_psn_key(config, arguments.recordings, arguments.issuer, print):
            sys.exit(1)


class Overlay(Command):
    name = "overlay"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        overlay = commands.add_parser(
            self.name,
            help="make the files that the Uplay overlay downloads, or look into its package",
            description="Make the files that the Uplay overlay downloads, or look into its "
            "package, Main.pkz.cpf, or another archive of its kind. An archive that is read is "
            "never changed.",
        ).add_subparsers(dest="overlay_command", required=True)
        for name, what in (
            ("list", "show the size and name of each file in the archive"),
            ("extract", "write the files of the archive into a new or empty folder"),
            ("verify", "say whether the archive is sound; exit 1 if it is not"),
        ):
            command = overlay.add_parser(name, help=what)
            command.add_argument("file", type=Path, metavar="FILE", help="the archive")
            if name == "extract":
                command.add_argument("folder", type=Path, metavar="FOLDER", help="where to write")
        building = overlay.add_parser(
            "build",
            parents=[settings],
            help="make the files that the overlay downloads, from Ubisoft's original files",
            description="Make the files that the overlay downloads, in the folder content of "
            "server.data, from Ubisoft's original files. Those are never changed. "
            "docs/uplay-package.md tells which they are.",
        )
        building.add_argument(
            "--source",
            type=Path,
            metavar="FOLDER",
            help="where the original files are (default: uplay in server.assets)",
        )
        building.add_argument(
            "--replace",
            action="store_true",
            help="also write over files in content that differ, which are kept otherwise",
        )

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            match arguments.overlay_command:
                case "list":
                    list_package(arguments.file, print)
                case "extract":
                    extract_package(arguments.file, arguments.folder, print)
                case "verify":
                    verify_package(arguments.file, print)
                case _:
                    config = load_config(arguments.config)
                    target = content_folder(config)
                    assert target  # a settings file always names a folder
                    source = arguments.source or config.assets / "uplay"
                    build(source, target, replace=arguments.replace, tell=print)
        except (ConfigError, PackageError, BuildError, OSError) as error:
            sys.exit(f"error: {error}")


class ImportGo(Command):
    name = "import-go"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        importing = commands.add_parser(
            self.name,
            parents=[settings],
            help="make the database from the one of the Go server",
            description="Make acb.sqlite, in the folder of server.data, from the database of the "
            "Go server. Stop that server first. Its database is only copied, and never changed. It "
            "stops if there is an acb.sqlite already. docs/players-and-accounts.md is the guide.",
        )
        importing.add_argument(
            "file", type=Path, metavar="FILE", help="the old database, acbserver.sqlite"
        )

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            import_database(load_config(arguments.config), arguments.file, print)
        except (ConfigError, ImportFailed) as error:
            sys.exit(f"error: {error}")


def _key_number(text: str) -> str:
    if not KEY_NUMBER.fullmatch(text.lower()):
        raise argparse.ArgumentTypeError(f"{text} is not 8 hex digits")
    return text.lower()
