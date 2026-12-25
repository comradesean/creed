"""What a simulated player has earned is there again after a restart of the server.

Over real UDP on loopback, on a bad network. Nothing here shows that the game itself works: that
takes a live test.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest
from psn_tickets import rpcn_key, rpcn_ticket
from server_log import ALL_IN_FILE, entries

from acb.app import App
from acb.builds import v1_00
from acb.config import Config
from acb.log import stop_logging
from acb.messages.ubi_account import UbiAccount
from acb.sim.client import Refused, ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.scenario import (
    Player,
    Progress,
    ServerAddress,
    make_progress,
    read_progress,
    report_action,
    signed_in,
)
from acb.storage import Database

KEY = rpcn_key()
FORM = UbiAccount(username="testplayer1", email="player1@example.com", password="invented1")
OTHER = UbiAccount(username="testplayer2", email="player2@example.com", password="invented2")
ACTION = "1"
AWARD = 25


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_logging()


@pytest.fixture(params=["off", "enforce"])
def config(request: pytest.FixtureRequest, tmp_path: Path) -> Config:
    """The public key is that of `KEY`, which only this test has."""
    assets = tmp_path / "assets"
    tree = assets / "gamesettings" / Path(v1_00.BUILD.settings_archive).stem
    tree.mkdir(parents=True)
    (tree / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
    (assets / "ticket_public.pem").write_bytes(KEY.pem)
    action = {"code": ACTION, "name": "Invented", "description": "", "award": AWARD, "gameCode": ""}
    (assets / "uplay").mkdir()
    (assets / "uplay" / "catalog.json").write_text(
        json.dumps({"rewards": [], "actions": [action]}), encoding="utf-8"
    )
    return Config(
        login_port=0,
        secure_port=0,
        http_port=0,
        assets=assets,
        runs=tmp_path / "runs",
        data=tmp_path / "data",
        ticket_trust=request.param,
        logging=ALL_IN_FILE,
    )


async def visit[T](
    server: App, form: UbiAccount, seed: int, play: Callable[[Player], Awaitable[T]]
) -> T:
    """What `play` finds or does as the player of this name, who then says goodbye."""
    # As lossy as `bad` in test_reach_menu.py, and for its reason.
    link = LossyLink(loss=0.1, duplicate=0.05, reorder=0.1, seed=seed)
    address = ServerAddress("127.0.0.1", server.http_port)
    account = 1000 + int(form.username[-1])
    async with signed_in(address, link, print, form.username) as player:
        await player.register(rpcn_ticket(KEY, form.username, account))
        found = await play(player)
        await player.client.close()
        return found


def stored(config: Config, principal: int) -> tuple[int, tuple[str, str] | None]:
    """The units and the PSN account, which no reply tells the game."""
    assert config.data is not None
    with closing(Database(config.data / "acb.sqlite", create=False)) as database:
        account = database.accounts.of_player(principal)
        assert account is not None
        return database.units.total(account.account), database.players.psn_account(principal)


def run(test: Callable[[], Awaitable[None]]) -> None:
    async def limited() -> None:
        async with asyncio.timeout(60):
            await test()

    asyncio.run(limited())


def test_progress_survives_a_restart(config: Config) -> None:
    # The other player is the older one, and so would be ahead of an equal.
    earned = Progress(
        principal=65537,
        username="testplayer1",
        experience=1250,
        actions=frozenset({ACTION}),
        rank=1,
    )
    kept = 10 + AWARD, ("RPCN", "1001") if config.ticket_trust == "enforce" else None

    async def before() -> None:
        async with App(config) as server:
            await visit(
                server, OTHER, 1, lambda player: make_progress(player, OTHER, 100, 400, ACTION)
            )
            made = await visit(
                server, FORM, 2, lambda player: make_progress(player, FORM, 250, 500, ACTION)
            )
            assert made == earned

    async def after() -> None:
        async with App(config) as server:
            assert await visit(server, FORM, 3, read_progress) == earned
            # The game reports all that was ever done, at each start.
            await visit(server, FORM, 4, lambda player: report_action(player, ACTION))
            assert await visit(server, FORM, 5, read_progress) == earned
            other = await visit(server, OTHER, 6, read_progress)
            assert (other.principal, other.experience, other.rank) == (65536, 1100, 2)
            [started] = [e for e in entries(server.run_folder) if e["event"] == "server.started"]
            assert started["players"] == 2

    run(before)
    assert stored(config, 65537) == kept
    run(after)
    assert stored(config, 65537) == kept


def test_somebody_who_has_an_account_cannot_begin_anew(config: Config) -> None:
    async def begin(player: Player) -> Progress:
        return await make_progress(player, FORM, 250, 500, ACTION)

    async def test() -> None:
        async with App(config) as server:
            await visit(server, FORM, 1, begin)
            with pytest.raises(ScenarioFailed, match="GetAccount: there is an account already"):
                await visit(server, FORM, 2, begin)

    run(test)


def test_without_a_ticket_the_simulated_player_proves_nothing(config: Config) -> None:
    """The simulator has no key, so it never gets into a strict server by itself."""

    async def test() -> None:
        async with App(config) as server:
            address = ServerAddress("127.0.0.1", server.http_port)
            link = LossyLink(0, 0, 0, seed=1)
            async with signed_in(address, link, print) as player:
                if config.ticket_trust == "off":
                    await player.register()
                    return
                with pytest.raises(Refused, match="RegisterEx"):
                    await player.register()

    run(test)
