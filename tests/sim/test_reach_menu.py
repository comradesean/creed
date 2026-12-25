"""Simulated players and the whole server, over real UDP on loopback.

Nothing here shows that the game itself works: that takes a live test.
"""

import asyncio
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from hashlib import sha1
from pathlib import Path

import pytest
from server_log import ALL_IN_FILE, entries, log_text

from acb import app
from acb.app import App
from acb.builds import v1_00
from acb.capture import Direction, Replay, read_capture
from acb.config import Config
from acb.formats import cxb
from acb.log import stop_logging
from acb.messages.authentication import Login, RequestTicket
from acb.messages.contacts import RetrieveGameSessionFromContact
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.news import (
    GetChannelsByTypes,
    GetNewsHeaders,
    GetNewsMessages,
    GetNumberOfNews,
    GetNumberOfNewsReply,
    NewsRecipient,
)
from acb.messages.persistent_store import GetItem
from acb.messages.player_stats import ReadPlayerStats
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import RegisterEx
from acb.messages.sony_np import LookupSceNpIds
from acb.messages.tracking_ext import GetTagConfiguration, GetTagConfigurationReply
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    UbiAccount,
)
from acb.messages.ubi_news import GetNewsChannel
from acb.messages.uplay_win import GetRewards, GetRewardsReply
from acb.rmc import Reply, Request, RequestEnvelope
from acb.sim import client as client_module
from acb.sim.client import Refused, ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.scenario import Player, ServerAddress, reach_menu, signed_in, simulate

ROOT = Path(__file__).parents[2]
ARCHIVE_SHA1 = "aae1a90c17b767f47fb05fd3329c754fc001ee9f"  # as in test_settings_archive.py
DENIED = 0x80010009

# The multiplayer program, in captured order.
MENU: list[type[Request]] = [
    RegisterEx,
    GetFileListOnGameStorage,
    GetItem,
    SetLocaleCode,
    GetNewsChannel,
    GetChannelsByTypes,
    GetNewsHeaders,
    GetNewsMessages,
    ReadPlayerStats,
    LookupSceNpIds,
    RetrieveGameSessionFromContact,
]
SINGLE_PLAYER: list[tuple[Request, type[Reply]]] = [
    (GetAccount(), GetAccountReply),
    (GetPrivileges(locale_code="en-US"), GetPrivilegesReply),
    (GetRewards(count=10, culture_name="en-US"), GetRewardsReply),
    (GetTagConfiguration(pid="65536"), GetTagConfigurationReply),
    (GetNumberOfNews(recipient=NewsRecipient(id=2, recipient_type=2)), GetNumberOfNewsReply),
]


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
        async with asyncio.timeout(60):
            await test()

    asyncio.run(limited())


def perfect() -> LossyLink:
    return LossyLink(0, 0, 0, seed=1)


# A test on such a link can fail by chance: ten attempts in a row are lost, and the server gives
# up, or the client reaches its limit of 15 seconds. At 20 % loss that was 15 of 20,000 ways to
# the menu, in virtual time, so nearly 1 % for ten seeds. At 10 % it was none of 20,000, and by
# the odds of ten lost attempts it is below 1 in 100,000. The command is what runs at 20 %.
#
# It is chance only if the client says "no answer", "never sent" or "never acknowledged", and the
# datagrams show ten attempts, or if the server's log has "a reply was never acknowledged" for
# this connection. Anything else is a bug, above all "the request was acknowledged" without that.
def bad(seed: int) -> LossyLink:
    return LossyLink(loss=0.1, duplicate=0.05, reorder=0.1, seed=seed)


def address(server: App) -> ServerAddress:
    return ServerAddress("127.0.0.1", server.http_port)


def said(lines: list[str], what: str) -> str:
    [line] = [line for line in lines if what in line]
    return line


def test_reach_menu(config: Config) -> None:
    lines: list[str] = []
    folder = Path()

    async def test() -> None:
        async with App(replace(config, traffic_log=True)) as server:
            nonlocal folder
            folder = server.run_folder
            await reach_menu(address(server), perfect(), lines.append)

    run(test)
    assert ARCHIVE_SHA1 in said(lines, "GetItem")
    assert "33499 bytes" in said(lines, "GetItem")
    asked: list[tuple[type[Request] | None, str]] = []
    for call in Replay(read_capture(folder / "traffic.acbcap").records):
        envelope = call.envelope
        if call.direction == Direction.INBOUND and isinstance(envelope, RequestEnvelope):
            kind = v1_00.BUILD.calls.find(envelope.protocol, envelope.method)
            name = Login.decode(envelope.body).username if kind is Login else ""
            asked.append((kind, name))
    login = [(Login, "Tracking"), (Login, "testplayer1"), (RequestTicket, "")]
    assert asked == login + [(kind, "") for kind in MENU]
    ends = [
        (each["vport"], each["reason"])
        for each in entries(folder)
        if each["event"] == "connection.closed" and each.get("player") == "testplayer1"
    ]
    assert ends.count((15, "disconnected")) == 2
    assert "ERROR" not in log_text(folder)


@dataclass
class Outcome:
    link: LossyLink
    lines: list[str]
    problem: ScenarioFailed | None = None


type Play = Callable[[ServerAddress, LossyLink, Callable[[str], None], str], Awaitable[None]]


def play_at_once(folder: Path, play: Play, seeds: int) -> list[Outcome]:
    """One player for each seed, all on one server, as each mostly waits."""

    async def one(server: App, seed: int, outcome: Outcome) -> None:
        name = f"testplayer{seed % 3 + 1}"
        try:
            await play(address(server), outcome.link, outcome.lines.append, name)
        except ScenarioFailed as problem:
            outcome.problem = problem

    async def test() -> None:
        async with App(server_config(folder)) as server:
            await asyncio.gather(*(one(server, seed, each) for seed, each in enumerate(found)))

    found = [Outcome(bad(seed), []) for seed in range(seeds)]
    run(test)
    return found


@pytest.fixture(scope="module")
def loss_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("loss")


@pytest.fixture(scope="module")
def outcomes(loss_folder: Path) -> list[Outcome]:
    return play_at_once(loss_folder, reach_menu, 10)


@pytest.mark.parametrize("seed", range(10))
def test_reach_menu_under_loss(outcomes: list[Outcome], seed: int) -> None:
    outcome = outcomes[seed]
    assert outcome.problem is None
    assert ARCHIVE_SHA1 in said(outcome.lines, "GetItem")
    assert "reached the multiplayer menu" in outcome.lines[-1]
    assert outcome.link.lost > 0


def test_no_call_runs_twice_under_loss(outcomes: list[Outcome], loss_folder: Path) -> None:
    """A client cannot see this, but the server's log can."""
    [folder] = loss_folder.glob("runs/*")
    calls = [
        each["calls"]
        for each in entries(folder)
        if each["event"] == "connection.closed" and each["reason"] == "disconnected"
    ]
    arrived = sum(outcome.problem is None for outcome in outcomes)
    assert calls.count(len(MENU)) == arrived
    assert set(calls) == {2, len(MENU)}  # Login and RequestTicket on the other port


async def ask_twice(
    server: ServerAddress, link: LossyLink, report: Callable[[str], None], name: str
) -> None:
    """Two downloads and some small calls, so that several replies wait at the same time."""

    async def small_calls(player: Player) -> None:
        for _ in range(3):
            await asyncio.gather(*(player.ask(*each) for each in SINGLE_PLAYER))

    async with signed_in(server, link, report, name) as player:
        await player.register()
        await asyncio.gather(player.download(), player.download(), small_calls(player))


@pytest.fixture(scope="module")
def asked_twice(tmp_path_factory: pytest.TempPathFactory) -> list[Outcome]:
    return play_at_once(tmp_path_factory.mktemp("twice"), ask_twice, 6)


@pytest.mark.parametrize("seed", range(6))
def test_several_replies_wait_under_loss(asked_twice: list[Outcome], seed: int) -> None:
    outcome = asked_twice[seed]
    assert outcome.problem is None
    assert sum(ARCHIVE_SHA1 in line for line in outcome.lines) == 2
    assert outcome.link.lost > 0


def test_the_calls_of_the_single_player_program(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server, signed_in(address(server), bad(1), print) as player:
            await player.register()
            for request, reply in SINGLE_PLAYER:
                await player.ask(request, reply)

    run(test)


def test_a_simulated_player_makes_an_account(config: Config) -> None:
    """With a password hash as it really is, which holds up the server."""
    form = UbiAccount(username="testplayer1", email="player1@example.com", password="invented1")

    async def test() -> None:
        async with App(config) as server, signed_in(address(server), perfect(), print) as player:
            await player.register()
            assert not (await player.ask(GetAccount(), GetAccountReply)).exists
            made = await player.ask(CreateAccount(account=form), CreateAccountReply)
            assert [problem.code for problem in made.problems] == []
            assert (await player.ask(GetAccount(), GetAccountReply)).exists

    run(test)


async def two(
    server: App, stack: AsyncExitStack[bool | None], link: Callable[[], LossyLink]
) -> list[Player]:
    names = "testplayer1", "testplayer2"
    players = [
        await stack.enter_async_context(signed_in(address(server), link(), print, name))
        for name in names
    ]
    for player in players:
        await player.register()
    return players


def test_two_players_download_at_once(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server, AsyncExitStack[bool | None]() as stack:
            one, other = await two(server, stack, lambda: bad(1))
            assert one.principal != other.principal
            for archive in await asyncio.gather(one.download(), other.download()):
                assert sha1(archive).hexdigest() == ARCHIVE_SHA1

    run(test)


def slowly(config: Config) -> Config:
    """A server that takes 2 seconds for the archive, so that a slow machine keeps up too."""
    slow = replace(config)
    object.__setattr__(slow, "fragment_pace_ms", 60)  # more than the settings allow
    return slow


async def under_way(player: Player, link: LossyLink) -> "asyncio.Task[bytes]":
    """A download of which some fragments have come, from a server that sends `slowly`."""
    before = link.carried
    download = asyncio.create_task(player.download())
    while link.carried < before + 14:
        await asyncio.sleep(0.005)
    assert not download.done()
    return download


def test_asking_for_the_archive_twice(config: Config) -> None:
    async def test() -> None:
        link = perfect()
        async with (
            App(slowly(config)) as server,
            signed_in(address(server), link, print) as player,
        ):
            await player.register()
            first = await under_way(player, link)
            for archive in await asyncio.gather(first, player.download()):
                assert sha1(archive).hexdigest() == ARCHIVE_SHA1

    run(test)


def test_a_player_that_vanishes_does_not_disturb_the_other(config: Config) -> None:
    async def test() -> None:
        links: list[LossyLink] = []

        def link() -> LossyLink:
            links.append(perfect())
            return links[-1]

        async with (
            App(slowly(config)) as server,
            AsyncExitStack[bool | None]() as stack,
        ):
            one, other = await two(server, stack, link)
            lost = await under_way(one, links[0])
            kept = await under_way(other, links[1])
            one.client.vanish()
            with pytest.raises(ScenarioFailed, match="GetItem"):
                await lost
            assert sha1(await kept).hexdigest() == ARCHIVE_SHA1
            # Whoever comes next is served too.
            await reach_menu(address(server), perfect(), print, "testplayer3")

    run(test)


def test_a_restarted_server_does_not_acknowledge_the_old_connection(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with AsyncExitStack[bool | None]() as stack:
            async with App(config) as server:
                player = await stack.enter_async_context(
                    signed_in(address(server), perfect(), print)
                )
                await player.register()
                ports = {
                    "login_port": server.login_port,
                    "secure_port": server.secure_port,
                    "http_port": server.http_port,
                }
            async with App(replace(config, **ports)) as server:  # type: ignore[arg-type]
                with monkeypatch.context() as faster:
                    faster.setattr(client_module, "_FIRST_WAIT", 0.005)
                    with pytest.raises(ScenarioFailed, match="SetLocaleCode.*20 attempts"):
                        await player.ask(SetLocaleCode(), SetLocaleCodeReply)
                await reach_menu(address(server), perfect(), print)

    run(test)


def test_an_unknown_version_is_refused(config: Config) -> None:
    unknown = "gamesettings_C60257_D50041_S6155.cxb"

    async def test() -> None:
        async with App(config) as server, signed_in(address(server), perfect(), print) as player:
            await player.register()
            listing = await player.ask(
                GetFileListOnGameStorage(max_elements=50, name=unknown),
                GetFileListOnGameStorageReply,
            )
            assert [file.size for file in listing.files] == [0]
            with pytest.raises(Refused, match="GetItem") as caught:
                await player.client.call(GetItem(name=unknown))
            assert caught.value.code == DENIED
            assert sha1(await player.download()).hexdigest() == ARCHIVE_SHA1

    run(test)


def changed(archive: bytes) -> bytes:
    at = len(archive) // 2
    return archive[:at] + bytes((archive[at] ^ 1,)) + archive[at + 1 :]


@pytest.mark.parametrize(
    "damage",
    [
        lambda archive: b"\xaa" * len(archive),
        changed,
        lambda archive: cxb.build([("globalparams", bytes(100))]),
        lambda archive: cxb.build([]),
    ],
    ids=["garbage", "one byte", "a block that cannot be unpacked", "no block"],
)
def test_a_damaged_archive_does_not_reach_the_menu(
    config: Config, monkeypatch: pytest.MonkeyPatch, damage: Callable[[bytes], bytes]
) -> None:
    """It has the listed size: the list is made from it."""

    def damaged(config: Config) -> dict[str, bytes]:
        return {name: damage(archive) for name, archive in original(config).items()}

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match="GetItem: the settings archive"):
                await reach_menu(address(server), perfect(), print)

    original = app.settings_archives
    monkeypatch.setattr(app, "settings_archives", damaged)
    run(test)


def test_a_server_that_is_not_there() -> None:
    async def test() -> None:
        with pytest.raises(ScenarioFailed, match="HTTP"):
            await reach_menu(ServerAddress("127.0.0.1", 1), perfect(), print)

    run(test)


# The command


def test_a_simulation_leaves_nothing_behind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    lines: list[str] = []
    run(lambda: simulate(None, 0.0, 1, lines.append))
    assert ARCHIVE_SHA1 in said(lines, "GetItem")
    assert "simulated" in lines[-1]
    assert list(tmp_path.iterdir()) == []


def test_simulate_touches_no_data_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Path("runtime", "assets", "gamesettings")
    shutil.copytree(ROOT / settings, tmp_path / settings)
    monkeypatch.chdir(tmp_path)
    lines: list[str] = []
    run(lambda: simulate(None, 0.0, 1, lines.append))
    assert "simulated" in lines[-1]
    assert [path.name for path in tmp_path.iterdir()] == ["runtime"]


def simulate_command(*arguments: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", "acb", "simulate", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_command() -> None:
    done = simulate_command("--loss", "0.1", "--seed", "3")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) > len(MENU)
    assert "simulated" in lines[-1]
    assert "seed 3" in lines[-1]


@pytest.mark.parametrize("wrong", [("--loss", "1.5"), ("--server", "nowhere.invalid")])
def test_the_command_refuses_what_makes_no_sense(wrong: tuple[str, str]) -> None:
    done = simulate_command(*wrong)
    assert done.returncode == 2
    assert wrong[1] in done.stderr
