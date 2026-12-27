"""The owner's commands for the players and their accounts. `Admin` does what they say."""

import argparse
import sys

from acb.admin import Admin, CommandFailed
from acb.commands.base import Command, Commands
from acb.config import ConfigError, load_config
from acb.startup import StartError

_PLAYER_HELP = "the player's name, or the number that accounts list shows"


class Accounts(Command):
    name = "accounts"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        accounts = commands.add_parser(
            self.name,
            help="list the players and their accounts, set a password, release a PSN account",
            description="Look after the players and their Ubisoft accounts, also while the server "
            "runs. docs/players-and-accounts.md is the guide.",
        ).add_subparsers(dest="accounts_command", required=True)
        accounts.add_parser(
            "list",
            parents=[settings],
            help="show each player with its number, its PSN binding and its Ubisoft account",
        )
        password = accounts.add_parser(
            "set-password",
            parents=[settings],
            help="ask for a new password of at most 16 characters for a Ubisoft account, which "
            "also unlocks it",
        )
        password.add_argument(
            "account", metavar="NAME", help="the account's username, e-mail address or number"
        )
        password.add_argument(
            "--sign-out",
            action="store_true",
            help="also sign out every player who is signed in to the account",
        )
        password.set_defaults(parser=password)
        releasing = accounts.add_parser(
            "release",
            parents=[settings],
            help="end a player's binding to a PSN account, so that the next valid ticket makes a "
            "new one",
        )
        releasing.add_argument("player", metavar="PLAYER", help=_PLAYER_HELP)

    def check_usage(
        self, parser: argparse.ArgumentParser, arguments: argparse.Namespace, unknown: list[str]
    ) -> None:
        if unknown and arguments.accounts_command == "set-password":
            # One of them may be a password, which must not be repeated.
            arguments.parser.error(
                "give only the NAME. The password is asked for, it is not an argument"
            )
        super().check_usage(parser, arguments, unknown)

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            admin = Admin(load_config(arguments.config), print)
            match arguments.accounts_command:
                case "list":
                    admin.list_accounts()
                case "set-password":
                    admin.set_password(arguments.account, sign_out=arguments.sign_out)
                case _:
                    admin.release(arguments.player)
        except (ConfigError, StartError, CommandFailed) as error:
            sys.exit(f"error: {error}")


class Grant(Command):
    name = "grant"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        grant = commands.add_parser(
            self.name,
            help="give a player extras, Uplay units or Uplay rewards",
            description="Give a player something that was not earned, also while the server runs. "
            "docs/players-and-accounts.md is the guide.",
        ).add_subparsers(dest="grant_command", required=True)
        for name, thing, what in (
            ("privilege", "ID", "extras, such as maps and characters, by number"),
            ("reward", "CODE", "Uplay rewards without charge, by code"),
        ):
            some = grant.add_parser(name, parents=[settings], help=f"give {what}")
            some.add_argument(
                "--list", action="store_true", help="show what there is, and give nothing"
            )
            some.add_argument("player", metavar="PLAYER", nargs="?", help=_PLAYER_HELP)
            some.add_argument(
                "what", metavar=thing, nargs="*", help="one or more of those in --list"
            )
            some.set_defaults(parser=some)
        units = grant.add_parser(
            "units", parents=[settings], help="add Uplay units to the player's Ubisoft account"
        )
        units.add_argument("player", metavar="PLAYER", help=_PLAYER_HELP)
        units.add_argument("amount", metavar="AMOUNT", help="how many; below 0 takes units away")

    def check_usage(
        self, parser: argparse.ArgumentParser, arguments: argparse.Namespace, unknown: list[str]
    ) -> None:
        super().check_usage(parser, arguments, unknown)
        if arguments.grant_command == "units":
            return
        if arguments.list and arguments.player is not None:
            arguments.parser.error("--list goes alone")
        if not arguments.list and not arguments.what:
            arguments.parser.error("give a PLAYER and what to grant, or --list")

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            admin = Admin(load_config(arguments.config), print)
            match arguments.grant_command:
                case "privilege" if arguments.list:
                    admin.list_privileges()
                case "privilege":
                    admin.grant_privileges(arguments.player, arguments.what)
                case "units":
                    admin.grant_units(arguments.player, arguments.amount)
                case _ if arguments.list:
                    admin.list_rewards()
                case _:
                    admin.grant_rewards(arguments.player, arguments.what)
        except (ConfigError, StartError, CommandFailed) as error:
            sys.exit(f"error: {error}")
