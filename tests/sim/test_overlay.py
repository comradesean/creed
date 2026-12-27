"""The simulated overlay and the simulated game, against the server with invented files.

Over real UDP and TCP on loopback. Nothing here shows that the real overlay works: that takes a live
test.
"""

import asyncio
import json
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest
from psn_tickets import rpcn_key, rpcn_ticket
from server_log import ALL_IN_FILE, entries

from acb.app import App
from acb.config import Config
from acb.log import label, stop_logging
from acb.messages.ubi_account import CreateAccount, CreateAccountReply, UbiAccount
from acb.messages.uplay_win import GetUserToken, GetUserTokenReply
from acb.sim.client import Refused, ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.overlay import (
    INVENTED_REWARD,
    OverlayPage,
    WebRefused,
    make_invented_files,
    open_overlay,
    overlay_connection,
    start_overlay,
)
from acb.sim.scenario import ServerAddress, signed_in, simulate
from acb.storage import Database
from acb.web import documents

KEY = rpcn_key()
FORM = UbiAccount(username="testplayer1", email="player1@example.com", password="invented1")
PACKAGE = ["/u/Uplay/Packages/1.0.1/Main.pkg", "/u/Uplay/Packages/1.0.1/Main.pkz.cpf"]


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_logging()


def make_config(folder: Path, trust: str = "off") -> Config:
    config = Config(
        login_port=0,
        secure_port=0,
        http_port=0,
        assets=folder / "assets",
        runs=folder / "runs",
        data=folder / "data",
        ticket_trust=trust,
        logging=ALL_IN_FILE,
    )
    make_invented_files(config)
    (config.assets / "ticket_public.pem").write_bytes(KEY.pem)
    return config


def address(server: App) -> ServerAddress:
    return ServerAddress("127.0.0.1", server.http_port)


def perfect() -> LossyLink:
    return LossyLink(0, 0, 0, seed=1)


def run(test: Callable[[], Awaitable[None]]) -> None:
    async def limited() -> None:
        async with asyncio.timeout(60):
            await test()

    asyncio.run(limited())


def said(lines: list[str], start: str) -> str:
    [line] = [each for each in lines if each.startswith(start)]
    return line


@pytest.mark.parametrize("loss", [0, 0.1])
def test_the_overlay_buys_and_the_game_is_told(tmp_path: Path, loss: float) -> None:
    config = make_config(tmp_path)
    lines: list[str] = []

    async def test() -> None:
        async with App(config) as server:
            link = LossyLink(loss, duplicate=loss / 4, reorder=loss / 2, seed=1)
            await open_overlay(address(server), link, lines.append)
            logged = entries(server.run_folder)

        # The menu named the reward, the overlay bought it, and then the game got it.
        assert said(lines, "BuyReward:") == f"BuyReward: {INVENTED_REWARD} for 10 units, 0 left"
        assert said(lines, "GetRewards:") == f"GetRewards: the game has {INVENTED_REWARD}"
        assert lines[-1].startswith("simulated: ")
        [bought] = [each for each in logged if each["event"] == "overlay.reward_bought"]
        assert (bought["reward"], bought["price"], bought["balance"]) == (INVENTED_REWARD, 10, 0)

        # The order and the header of the look on 2026-12-25.
        requests = [each for each in logged if each["event"] == "web.request"]
        requests = [each for each in requests if "OnlineConfig" not in each["path"]]
        assert [each["path"] for each in requests[:2]] == PACKAGE
        [given] = [each for each in logged if each["event"] == "overlay.token_given"]
        nobody = label("")
        assert given["token_label"] != nobody
        assert [each["token_label"] for each in requests[:2]] == [nobody, nobody]
        assert {each["token_label"] for each in requests[2:]} == {given["token_label"]}
        assert {each["status"] for each in requests} == {200}

    run(test)
    assert config.data is not None
    with closing(Database(config.data / "acb.sqlite", create=False)) as database:
        account = database.accounts.of_player(65536)
        assert account is not None
        assert account.quote == "Nothing%20is%20true"
        assert database.units.balance(account.account) == 0


def test_the_overlay_with_enforce(tmp_path: Path) -> None:
    config = make_config(tmp_path, "enforce")

    async def test() -> None:
        async with App(config) as server:
            ticket = rpcn_ticket(KEY)
            async with signed_in(address(server), perfect(), print) as game:
                await game.register(ticket)
                await game.ask(CreateAccount(account=FORM), CreateAccountReply)
                await game.client.close()
            async with start_overlay(address(server), perfect(), print, ticket=ticket) as page:
                assert (await page.menu()).user == "65536"

            async with overlay_connection(address(server), perfect(), print) as (player, bases):
                with pytest.raises(Refused, match="RegisterEx"):
                    await player.register()
                token = (await player.ask(GetUserToken(), GetUserTokenReply)).token
                assert token == ""
                page = OverlayPage(address(server), bases, token, print)
                menu = await page.menu()
                assert (menu.user, menu.balance) == ("0", 0)
                assert INVENTED_REWARD in menu.rewards
                with pytest.raises(WebRefused, match="BuyReward: status 403, UbiAccountNotFound"):
                    await page.buy(INVENTED_REWARD)

    run(test)


def test_without_an_account_the_overlay_stops_before_its_token(tmp_path: Path) -> None:
    config = make_config(tmp_path)

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match="GetAccount: no account"):
                async with start_overlay(address(server), perfect(), print):
                    pytest.fail("it went on")
            events = [each["event"] for each in entries(server.run_folder)]
            assert "overlay.token_given" not in events

    run(test)


def test_a_missing_file_is_a_failure(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    assert config.data is not None
    (config.data / "content" / "Games" / "Common" / "iconList.xml").unlink()

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(WebRefused, match=r"iconList\.xml: status 404"):
                await open_overlay(address(server), perfect(), print)

    run(test)


def test_a_reward_that_is_too_expensive_is_a_failure(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    catalog = config.assets / "uplay" / "catalog.json"
    content = json.loads(catalog.read_text(encoding="utf-8"))
    content["rewards"][0]["tokenCost"] = 11
    catalog.write_text(json.dumps(content), encoding="utf-8")

    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match="menu: no reward for 10 units"):
                await open_overlay(address(server), perfect(), print)

    run(test)


def test_a_menu_without_an_action_is_a_failure(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    catalog = config.assets / "uplay" / "catalog.json"
    content = json.loads(catalog.read_text(encoding="utf-8"))
    content["actions"] = []
    catalog.write_text(json.dumps(content), encoding="utf-8")
    menu_is_refused(config, "menu: Actions/Achievement is empty or missing")


# What the page finds by its name, as the parent and the element. docs/mainfeu-map.md, 3.3.
@pytest.mark.parametrize(
    ("parent", "name", "missing"),
    [
        ("UplayBootstrap", "Games", "Games/Game/Code"),
        ("Games", "Game", "Games/Game/Code"),
        ("UplayBootstrap", "Actions", "Actions/Achievement"),
        ("Actions", "Achievement", "Actions/Achievement"),
        ("Game", "Name", "Name"),
        ("Reward", "Name", "Name"),
        ("Achievement", "Name", "Name"),
        ("Game", "ImagesLocalized", "ImagesLocalized/ImageLocalized"),
        ("Reward", "ImagesLocalized", "ImagesLocalized/ImageLocalized"),
        ("Achievement", "ImagesLocalized", "ImagesLocalized/ImageLocalized"),
        ("ImagesLocalized", "ImageLocalized", "ImagesLocalized/ImageLocalized"),
        ("ImageLocalized", "Code", "ImagesLocalized/ImageLocalized"),
        ("ImageLocalized", "Url", "Url"),
        ("RewardPlatformDataContract", "PlatformCode", "PlatformCode"),
        ("AchievementPlatform", "PlatformCode", "PlatformCode"),
        ("User", "IsUplayUser", "User/IsUplayUser"),
        ("ExternalAccount", "ExternalAccountType", "ExternalAccountType"),
    ],
)
def test_a_wrong_name_in_the_menu_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parent: str, name: str, missing: str
) -> None:
    add = documents._add

    def renamed(to: Element, element: str, value: str | int = "") -> Element:
        wrong = (to.tag, element) == (parent, name)
        return add(to, "Renamed" if wrong else element, value)

    monkeypatch.setattr(documents, "_add", renamed)
    menu_is_refused(make_config(tmp_path), f"menu: .*{missing}")


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        ("IsUplayUser", False, "User/IsUplayUser is not true"),
        ("ExternalAccountType", "xboxlive", "ExternalAccountType is not psn"),
        ("PlatformCode", "PC", "PlatformCode is not PS3"),
        ("Url", "", "Url is empty or missing"),
    ],
)
def test_a_wrong_value_in_the_menu_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str | int, problem: str
) -> None:
    add = documents._add

    def changed(to: Element, element: str, given: str | int = "") -> Element:
        return add(to, element, value if element == name else given)

    monkeypatch.setattr(documents, "_add", changed)
    menu_is_refused(make_config(tmp_path), f"menu: .*{problem}")


def menu_is_refused(config: Config, problem: str) -> None:
    async def test() -> None:
        async with App(config) as server:
            with pytest.raises(ScenarioFailed, match=problem):
                await open_overlay(address(server), perfect(), print)

    run(test)


def test_simulate_overlay_writes_nothing_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here, temporary = tmp_path / "here", tmp_path / "temporary"
    here.mkdir()
    temporary.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    lines: list[str] = []
    run(lambda: simulate(None, 0.0, 1, lines.append, overlay=True))
    assert lines[-2].startswith("simulated: ")
    assert lines[-1].startswith("simulated network: 0 of ")
    assert list(here.iterdir()) == []
    assert list(temporary.iterdir()) == []


def simulate_command(folder: Path, *arguments: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", "acb", "simulate", *arguments],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_command(tmp_path: Path) -> None:
    """Also without the assets of the repository."""
    done = simulate_command(tmp_path, "--overlay", "--game", "1.05", "--loss", "0.1", "--seed", "3")
    assert done.returncode == 0, done.stderr
    assert "simulated: " in done.stdout.splitlines()[-2]


@pytest.mark.parametrize("other", [("--server", "127.0.0.1"), ("--players", "2")])
def test_the_command_takes_no_other_scenario_with_it(
    tmp_path: Path, other: tuple[str, str]
) -> None:
    done = simulate_command(tmp_path, "--overlay", *other)
    assert done.returncode == 2
    assert f"--overlay does not go with {other[0]}" in done.stderr
