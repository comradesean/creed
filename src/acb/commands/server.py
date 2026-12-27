"""The commands that run a server, or try whether one could run."""

import argparse
import asyncio
import sys
from ipaddress import AddressValueError, IPv4Address

from acb.app import serve
from acb.builds.all import ALL_BUILDS
from acb.check import ERROR, check
from acb.commands.base import Command, Commands
from acb.config import ConfigError, load_config
from acb.sim import ScenarioFailed, ServerAddress, simulate
from acb.startup import StartError


class Serve(Command):
    name = "serve"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        commands.add_parser(self.name, parents=[settings], help="run the server, until Ctrl-C")

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            asyncio.run(serve(load_config(arguments.config)))
        except (ConfigError, StartError) as error:
            sys.exit(f"error: {error}")


class Check(Command):
    name = "check"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        commands.add_parser(
            self.name,
            parents=[settings],
            help="say what would stop the server from starting; exit 1 if anything would",
        )

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            lines = check(load_config(arguments.config))
        except ConfigError as error:
            sys.exit(f"error: {error}")
        for line in lines:
            print(line)
        if any(line.startswith(ERROR) for line in lines):
            sys.exit(1)
        print("the server can start")


_BUILDS = {build.name: build for build in ALL_BUILDS}
_BOTH = "both"


class Simulate(Command):
    name = "simulate"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        simulated = commands.add_parser(
            self.name,
            help="take a simulated player to the multiplayer menu, two through a match, or one "
            "through the Uplay overlay; exit 1 if that fails",
            description="Take a simulated player from the first request to the multiplayer menu, "
            "two through a match, or one through the Uplay overlay, on a network that loses, swaps "
            "and doubles datagrams. This does not show that the game itself works.",
        )
        simulated.add_argument(
            "--server",
            type=_server,
            metavar="ADDRESS",
            help="the IPv4 address of a running server with HTTP on port 80 (default: a server of "
            "its own, which is gone afterwards)",
        )
        simulated.add_argument(
            "--loss",
            type=_share,
            default=0.2,
            help="the share of datagrams that is lost each way, from 0 to below 1; half as many "
            "are swapped and a quarter doubled (default: %(default)s)",
        )
        simulated.add_argument(
            "--seed",
            type=int,
            default=1,
            help="another number, other losses (default: %(default)s)",
        )
        simulated.add_argument(
            "--players",
            type=int,
            choices=(1, 2),
            default=1,
            help="1 goes to the menu; 2 share a match, and a third looks at it from outside "
            "(default: %(default)s)",
        )
        simulated.add_argument(
            "--overlay",
            action="store_true",
            help="open a simulated Uplay overlay, buy a reward in it and find it in the game, on a "
            "server of its own with invented files; not with --server or --players 2",
        )
        simulated.add_argument(
            "--game",
            choices=(*_BUILDS, _BOTH),
            default=ALL_BUILDS[0].name,
            help="the version of the game that the players have; with both, two of 1.05 share a "
            "match that one of 1.0 must not see, and then one of the two plays 1.0 with the same "
            "progress, on a server of its own, whatever --players is; both does not go with "
            "--server or --overlay (default: %(default)s)",
        )
        simulated.set_defaults(parser=simulated)

    def check_usage(
        self, parser: argparse.ArgumentParser, arguments: argparse.Namespace, unknown: list[str]
    ) -> None:
        super().check_usage(parser, arguments, unknown)
        server = "--server", arguments.server is not None
        excluded = {}
        if arguments.game == _BOTH:
            excluded["--game both"] = server, ("--overlay", arguments.overlay)
        if arguments.overlay:
            excluded["--overlay"] = server, ("--players", arguments.players != 1)
        for option, others in excluded.items():
            for other, given in others:
                if given:
                    arguments.parser.error(f"{option} does not go with {other}")

    def run(self, arguments: argparse.Namespace) -> None:
        both = arguments.game == _BOTH
        simulation = simulate(
            arguments.server,
            arguments.loss,
            arguments.seed,
            print,
            players=arguments.players,
            overlay=arguments.overlay,
            build=ALL_BUILDS[0] if both else _BUILDS[arguments.game],
            both=both,
        )
        try:
            asyncio.run(simulation)
        except (ScenarioFailed, StartError) as error:
            sys.exit(f"error: simulated player: {error}")


def _share(text: str) -> float:
    share = float(text)
    if not 0 <= share < 1:
        raise argparse.ArgumentTypeError(f"{text} is not from 0 to below 1")
    return share


def _server(text: str) -> ServerAddress:
    try:
        return ServerAddress(str(IPv4Address(text)))
    except AddressValueError:
        raise argparse.ArgumentTypeError(f"{text} is not an IPv4 address") from None
