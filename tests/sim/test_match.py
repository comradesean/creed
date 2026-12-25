"""Simulated matches on the whole server, over real UDP on loopback.

Nothing here shows that the game itself works: that takes a live test.
"""

import asyncio
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from server_log import ALL_IN_FILE, entries, log_text

from acb.app import App
from acb.config import Config
from acb.game import GameSession, Sessions
from acb.log import stop_logging
from acb.messages.game_session import SessionSearchResult
from acb.messages.nat_traversal import InitiateProbe
from acb.prudp import Transport
from acb.services.nat_traversal import NatTraversalService
from acb.sim import client as client_module
from acb.sim.client import ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.match import Match, find_nothing, play_match, search
from acb.sim.scenario import Player, ServerAddress, signed_in

ROOT = Path(__file__).parents[2]

type Links = tuple[LossyLink, LossyLink, LossyLink]
type Names = tuple[str, str, str]


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_logging()


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return server_config(tmp_path)


def server_config(folder: Path) -> Config:
    return Config(
        login_port=0,
        secure_port=0,
        http_port=0,
        assets=ROOT / "runtime" / "assets",
        runs=folder / "runs",
        data=folder / "data",
        logging=ALL_IN_FILE,
    )


def run(test: Callable[[], Awaitable[None]]) -> None:
    async def limited() -> None:
        async with asyncio.timeout(100):
            await test()

    asyncio.run(limited())


def address(server: App) -> ServerAddress:
    return ServerAddress("127.0.0.1", server.http_port)


def perfect() -> LossyLink:
    return LossyLink(0, 0, 0, seed=1)


def perfect_links() -> Links:
    return perfect(), perfect(), perfect()


# As lossy as `bad` in test_reach_menu.py, and for its reason: at 20 % a match can fail by chance.
# That was 11 of 6,240 matches, so about 2 % for ten seeds. The command is what runs at 20 %.
def lossy_links(seed: int) -> Links:
    one, two, three = (
        LossyLink(loss=0.1, duplicate=0.05, reorder=0.1, seed=3 * seed + number)
        for number in range(3)
    )
    return one, two, three


def names_of(match: int) -> Names:
    """Matches at the same time need players of their own."""
    one, two, three = (f"player{3 * match + number:02}" for number in (1, 2, 3))
    return one, two, three


def test_a_match(config: Config) -> None:
    lines: list[str] = []

    async def test() -> None:
        async with App(config) as server:
            await play_match(address(server), perfect_links(), lines.append)
            assert list(server.matchmaking.sessions) == []
            assert "ERROR" not in log_text(server.run_folder)

    run(test)
    assert lines[-1].startswith("simulated: testplayer1 and testplayer2 shared a match")
    seen = [line for line in lines if line.startswith("testplayer3: SearchSessions")]
    assert seen == [
        "testplayer3: SearchSessions: session 1, hosted by testplayer1, players: 2",
        "testplayer3: SearchSessions: session 1, hosted by testplayer1, players: 2",
        "testplayer3: SearchSessions: session 1, hosted by testplayer2, players: 1",
        "testplayer3: SearchSessions: session 1, hosted by testplayer2, players: 1",
        "testplayer3: SearchSessions: nothing, as expected",
    ]


@dataclass
class Outcome:
    links: Links
    lines: list[str]
    problem: ScenarioFailed | None = None


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory: pytest.TempPathFactory) -> list[Outcome]:
    """One match for each seed, all on one server, as each mostly waits."""

    async def one(server: App, seed: int, outcome: Outcome) -> None:
        try:
            await play_match(
                address(server),
                outcome.links,
                outcome.lines.append,
                mode=seed + 1,
                names=names_of(seed),
            )
        except ScenarioFailed as problem:
            outcome.problem = problem

    async def test() -> None:
        async with App(server_config(tmp_path_factory.mktemp("matches"))) as server:
            await asyncio.gather(*(one(server, seed, each) for seed, each in enumerate(found)))

    found = [Outcome(lossy_links(seed), []) for seed in range(10)]
    with pytest.MonkeyPatch.context() as patch:
        # The 30 players are all new, and come from one address.
        patch.setattr("acb.services.authentication._MOST_NEW", 30)
        run(test)
    return found


@pytest.mark.parametrize("seed", range(10))
def test_a_match_under_loss(outcomes: list[Outcome], seed: int) -> None:
    outcome = outcomes[seed]
    assert outcome.problem is None
    assert "shared a match" in outcome.lines[-1]
    assert all(link.lost > 0 for link in outcome.links)


def test_a_match_hosted_on_port_14(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server:
            await play_match(address(server), perfect_links(), print, host_port=14)
            found = [
                (each["event"], each.get("player"), each.get("identity"))
                for each in entries(server.run_folder)
                if each.get("vport") == 14
            ]
            names = {event for event, _, _ in found}
            assert names >= {"connection.opened", "connection.closed"}
            assert ("connection.opened", "testplayer1", "identified by its ticket") in found
            assert "testplayer2" not in [player for _, player, _ in found]

    run(test)


@asynccontextmanager
async def console(server: App, name: str) -> AsyncIterator[Player]:
    async with signed_in(address(server), perfect(), print, name) as player:
        await player.register()
        await player.download()
        yield player


def test_a_guest_that_vanishes_frees_its_seat(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("acb.prudp.transport._SILENCE_CHECK", 0.2)

    async def players_seen(player: Player) -> int:
        [session] = await search(player, 4)
        return {each.id: each.value for each in session.properties}[5]

    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
            console(server, "testplayer3") as third,
        ):
            match = await Match.create(host, 4)
            await match.seat(guest)
            await match.find(third)
            guest.client.vanish()
            # Only from here on, or a slow sign-in would end those who wait for it.
            monkeypatch.setattr("acb.prudp.transport._MAX_SILENCE", 1.0)
            while await players_seen(third) != 1:
                await find_nothing(host, 5)  # it must not fall silent either
                await asyncio.sleep(0.05)
            match.players.remove(guest)
            await match.find(third)

    run(test)


def test_two_matches_at_once_do_not_mix(config: Config) -> None:
    """Each fails if it finds anything but its own session."""

    async def test() -> None:
        async with App(config) as server:
            await asyncio.gather(
                play_match(address(server), perfect_links(), print, mode=4),
                play_match(address(server), perfect_links(), print, mode=5, names=names_of(0)),
            )
            assert list(server.matchmaking.sessions) == []

    run(test)


# A server with a fault does not get through


def test_a_server_that_sends_no_probe_fails_the_scenario(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "_LIMIT", 3.0)
    monkeypatch.setattr(Transport, "push", lambda self, connection, message: True)

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match="InitiateProbe: the server did not call"):
                await play_match(address(server), perfect_links(), print)

    run(test)


HOST, GUEST, THIRD = 65536, 65537, 65538  # in the order in which they sign in


@pytest.mark.parametrize(
    ("told", "surprised"),
    [
        ((HOST, HOST), "testplayer1"),
        ((HOST, GUEST), "testplayer2"),
        ((HOST, THIRD), "testplayer3"),
        ((HOST, GUEST, THIRD), "testplayer2"),
    ],
    ids=["twice", "to the guest too", "to a stranger too", "to everybody"],
)
def test_a_probe_that_nobody_should_get_fails_the_scenario(
    config: Config, monkeypatch: pytest.MonkeyPatch, told: tuple[int, ...], surprised: str
) -> None:
    def introduce(self: NatTraversalService, probe: InitiateProbe, principal: int) -> bool | None:
        assert principal == HOST
        sent = [original(self, probe, each) for each in told]
        return all(sent)

    original = NatTraversalService._introduce
    monkeypatch.setattr(NatTraversalService, "_introduce", introduce)

    async def test() -> None:
        async with App(config) as server:
            problem = f"InitiateProbe: a call that {surprised} should not get"
            with pytest.raises(ScenarioFailed, match=problem):
                await play_match(address(server), perfect_links(), print)

    run(test)


def without_a_map(self: GameSession) -> SessionSearchResult:
    result = _result(self)
    result.properties = [each for each in result.properties if each.id != 0x65]
    return result


_result = GameSession.result


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({(GameSession, "result"): without_a_map}, "property 0x65 is missing"),
        ({(Sessions, "publish"): lambda *_: None}, "not the addresses that the host published"),
        ({(Sessions, "update"): lambda *_: None}, "property 0x6f is 0, not 3"),
        ({(Sessions, "migrate"): lambda self, key, caller: key}, "0 sessions where 1 is"),
        ({(Sessions, "remove"): lambda *_: None}, "property 0x5 is 2, not 1"),
    ],
    ids=["a missing property", "old addresses", "an old value", "no successor", "a taken seat"],
)
def test_what_the_third_player_must_not_see(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[tuple[type, str], Callable[..., Any]],
    problem: str,
) -> None:
    for (kind, name), function in changes.items():
        monkeypatch.setattr(kind, name, function)

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match=f"SearchSessions: .*{problem}"):
                await play_match(address(server), perfect_links(), print)

    run(test)


# The command


def simulate_command(*arguments: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", "acb", "simulate", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_command_with_two_players() -> None:
    done = simulate_command("--players", "2", "--loss", "0", "--seed", "3")
    assert done.returncode == 0, done.stderr
    *_, end, network = done.stdout.splitlines()
    assert end.startswith("simulated: testplayer1 and testplayer2 shared a match")
    assert network.startswith("simulated network: 0 of ")
    assert network.endswith("seed 3")


def test_the_command_knows_no_third_number_of_players() -> None:
    assert simulate_command("--players", "3").returncode == 2
