"""The Uplay overlay from its start to a purchase, and the game before and after it, simulated.

The order of the calls, and which requests have the header `Token`, are those of the real overlay on
2026-12-25 (docs/uplay.md, "Authentication on the REST surface"). It did not buy or change anything
then, so those requests are made as its page's code makes them. Replies are read by the rules of
docs/mainfeu-map.md, 3.0 to 3.3: any status but 200 and any empty body is a failure, and the names
of elements are compared exactly.

What it leaves out: the ten seconds before the page asks for its texts, the unpacking of the
package, and the pictures that only the package names.
"""

import asyncio
import http.client
import json
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from acb.builds import GameBuild
from acb.config import Config
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    UbiAccount,
)
from acb.messages.uplay_win import GetRewards, GetRewardsReply, GetUserToken, GetUserTokenReply
from acb.sim.behaviour import USUAL_BUILD
from acb.sim.client import ScenarioFailed, SimulatedClient
from acb.sim.invented import make_settings
from acb.sim.link import LossyLink
from acb.sim.scenario import (
    HTTP_LIMIT,
    SINGLE_PLAYER,
    Player,
    Report,
    ServerAddress,
    config_value,
    get_ticket,
    login_server,
    online_config,
    signed_in,
)

_VPORT = 14  # docs/uplay.md, "Identity"
_PLATFORM = "PS3"
_GAME = "ACB"
_CULTURE = "en-US"
_MOST_ROWS = 500  # what the page asks for
_CONTRACTS = (
    "http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts"
)
# As the overlay's own client sends them. The versions are not known, and nothing looks at them.
_HEADERS = {"User-Agent": "UPLAYPS3", "MIME-Version": "1.0", "Connection": "close"}
_POST_HEADERS = {"Content-Type": "text/html; charset=utf-8", "Expect": "100-continue"}

_QUOTE = "Nothing is true"
_FORM = UbiAccount(username="testplayer1", email="player1@example.com", password="invented1")

#: What a new account can just pay for in the shop of `make_invented_files`.
INVENTED_REWARD = "INVENTED01"


class WebRefused(ScenarioFailed):
    """The overlay would take this answer of the web server for a failure."""

    def __init__(self, what: str, status: int, fault: str) -> None:
        super().__init__(f"{what}: status {status}, {fault or 'without a reason'}")


@dataclass(frozen=True)
class Bases:
    """The addresses in the overlay's settings, as paths. The host is that of the settings."""

    package: str
    content: str
    services: str

    @classmethod
    def read(cls, config: str) -> "Bases":
        def path(name: str) -> str:
            found = urlsplit(config_value(config, name)).path
            if not found.endswith("/"):
                raise ScenarioFailed(f"HTTP: the reply has no address in {name}")
            return found

        return cls(
            package=path("uplay_PackageBaseUrl"),
            content=path("uplay_DynContentBaseUrl"),
            services=path("uplay_WebServiceBaseUrl") + "XML/",
        )


@dataclass(frozen=True)
class Menu:
    """What the page takes from the menu document."""

    user: str
    balance: int
    quote: str
    avatar: str  # the number of an icon
    rewards: Mapping[str, int]  # the prices of those that are not owned, by code
    pictures: list[str] = field(repr=False)


class OverlayPage:
    """What the overlay asks the web server. Without a token it is nobody's."""

    def __init__(self, server: ServerAddress, bases: Bases, token: str, report: Report) -> None:
        self._server = server
        self._bases = bases
        self._token = token
        self._report = report

    async def load_package(self) -> None:
        """Comes before the token is handed on, so it goes without."""
        for name in ("Main.pkg", "Main.pkz.cpf"):
            data = await self._ask(name, self._bases.package + name, token=False)
            self._report(f"{name}: {len(data)} bytes")

    async def load_content(self) -> dict[str, str]:
        """The texts and the list of icons. The paths of the icons' small pictures, by number."""
        await self._file(f"UPlay10/Localized/{_CULTURE.lower()}.xml")
        name = "Games/Common/iconList.xml"
        listed = _parsed(name, await self._file(name)).getElementsByTagName("icon")
        self._report(f"texts and {len(listed)} icons")
        return {each.getAttribute("id"): each.getAttribute("smallUrl") for each in listed}

    async def load_pictures(self, names: list[str]) -> None:
        for name in names:
            await self._file(name)
        self._report(f"{len(names)} pictures")

    async def menu(self) -> Menu:
        root = await self._service("menu", f"UplayUserId/{_PLATFORM}/{_GAME}/{_CULTURE}/")
        games = _all(root, "UplayGames", "Game")
        if not any(_text(each, "Code") == _GAME for each in games):
            raise ScenarioFailed("menu: the game is not in it, so the page would show nothing")
        # Without this the page counts no action and no reward of the game.
        if not any(_text(each, "Code") == _GAME for each in _all(root, "Games", "Game")):
            raise ScenarioFailed(f"menu: Games/Game/Code is not {_GAME}")
        _expect("menu", root, "User", "IsUplayUser", value="true")
        account = ("User", "ExternalAccounts", "ExternalAccount", "ExternalAccountType")
        _expect("menu", root, *account, value="psn")

        actions = _all(root, "Actions", "Achievement")
        if not actions:
            raise ScenarioFailed("menu: Actions/Achievement is empty or missing")
        for each in actions:
            _needed("menu", each, "Code")
            platform = ("Platforms", "AchievementPlatform")
            _expect("menu", each, *platform, "PlatformCode", value=_PLATFORM)
        rewards = {}
        for each in _all(root, "Rewards", "Reward"):
            platform = ("Platforms", "RewardPlatformDataContract")
            _expect("menu", each, *platform, "PlatformCode", value=_PLATFORM)
            # The page looks at the first platform only.
            if _text(each, *platform, "Purchased") != "true":
                rewards[_needed("menu", each, "Code")] = _number("menu", _text(each, "Value"))

        images: list[str] = []
        for each in games + actions + _all(root, "Rewards", "Reward"):
            _needed("menu", each, "Name")
            images += _images("menu", each)
        profile = {
            _text(each, "Field").lower(): _text(each, "Value")
            for each in _all(root, "User", "Profile", "UserProfileData")
        }
        menu = Menu(
            user=_needed("menu", root, "User", "Id"),
            balance=_number("menu", _text(root, "AccountBalance")),
            quote=unquote(profile.get("quote", "")),
            avatar=profile.get("avatar", ""),
            rewards=rewards,
            pictures=list(dict.fromkeys(images)),
        )
        self._report(f"menu: {menu.balance} units, {len(rewards)} rewards to buy")
        return menu

    async def help(self) -> None:
        path = f"getHelpSections/{_GAME}/{_PLATFORM}/{_CULTURE}/?sectionDepthLevel=1"
        await self._service("getHelpSections", path)

    async def buy(self, code: str) -> int:
        """The new balance."""
        root = await self._service(
            "BuyReward",
            f"UplayUserId/Rewards/{_PLATFORM}",
            '<BuyRewardRESTXML xmlns="http://tempuri.org/"><accountType>UplayPoint</accountType>'
            f"<rewardCode>{code}</rewardCode></BuyRewardRESTXML>",
        )
        return abs(_number("BuyReward", _text(root)))

    async def history(self) -> dict[str, int]:
        """The units of each entry, by its code."""
        path = f"UplayUserId/History/{_CULTURE}/?pCode={_PLATFORM}&max={_MOST_ROWS}&start=0"
        entries = _all(await self._service("History", path), "UserHistory")
        self._report(f"History: {len(entries)} entries")
        return {
            _needed("History", each, "Code"): _number("History", _text(each, "Value"))
            for each in entries
        }

    async def change_quote(self, text: str) -> None:
        root = await self._service(
            "Profile",
            "UplayUserId/Profile",
            f'<ArrayOfUserProfileData xmlns="{_CONTRACTS}" xmlns:i="http://tempuri.org">'
            f"<UserProfileData><Field>Quote</Field><Value>{quote(text)}</Value></UserProfileData>"
            "</ArrayOfUserProfileData>",
        )
        if _text(root) == "0":
            raise ScenarioFailed("Profile: 0, which is a failure to the page")
        self._report("Profile: the quote is changed")

    async def _file(self, name: str) -> bytes:
        """The list of icons has a slash before each name, and the menu has none."""
        return await self._ask(name, self._bases.content + quote(name.removeprefix("/")))

    async def _service(self, what: str, path: str, body: str = "") -> minidom.Element:
        return _parsed(what, await self._ask(what, self._bases.services + path, body))

    async def _ask(self, what: str, path: str, body: str = "", *, token: bool = True) -> bytes:
        headers = _HEADERS | (_POST_HEADERS if body else {})
        if token:
            headers["Token"] = self._token
        return await asyncio.to_thread(self._request, what, path, body, headers)

    def _request(self, what: str, path: str, body: str, headers: dict[str, str]) -> bytes:
        """The overlay takes any body for a POST and no body for a GET."""
        server = self._server
        connection = http.client.HTTPConnection(server.host, server.http_port, timeout=HTTP_LIMIT)
        method = "POST" if body else "GET"
        try:
            with closing(connection):
                connection.request(method, path, body.encode() or None, headers)
                response = connection.getresponse()
                data = response.read()
        except (OSError, http.client.HTTPException) as error:
            raise ScenarioFailed(f"{what}: no answer: {error}") from None
        if response.status != 200 or not data:
            raise WebRefused(what, response.status, _fault(data))
        return data


@asynccontextmanager
async def overlay_connection(
    server: ServerAddress,
    link: LossyLink,
    report: Report,
    name: str = "testplayer1",
    *,
    build: GameBuild = USUAL_BUILD,
) -> AsyncIterator[tuple[Player, Bases]]:
    """The overlay's settings and its connection to the secure port, before it registers. In the end
    the overlay is gone without a word, as in `signed_in`."""
    config = await asyncio.to_thread(online_config, server, SINGLE_PLAYER)
    bases = Bases.read(config)
    login = SimulatedClient(*login_server(config), link, _VPORT, build=build)
    secure, ticket = await get_ticket(login, name)
    client = SimulatedClient(*secure, link, _VPORT, build=build)
    try:
        await client.connect(ticket)
        yield Player(client, ticket.principal, name, report), bases
    finally:
        client.vanish()


@asynccontextmanager
async def start_overlay(
    server: ServerAddress,
    link: LossyLink,
    report: Report,
    name: str = "testplayer1",
    *,
    ticket: bytes | None = None,
    build: GameBuild = USUAL_BUILD,
) -> AsyncIterator[OverlayPage]:
    """The overlay with the player's token, before it loads anything. `ticket` is that of PSN."""
    connection = overlay_connection(server, link, report, name, build=build)
    async with connection as (player, bases):
        await player.register(ticket)
        if not (await player.ask(GetAccount(), GetAccountReply)).exists:
            raise ScenarioFailed("GetAccount: no account, so the overlay stops at its login screen")
        token = (await player.ask(GetUserToken(), GetUserTokenReply)).token
        report("GetUserToken: a token" if token else "GetUserToken: an empty text")
        yield OverlayPage(server, bases, token, report)
        await player.client.close()


async def open_overlay(
    server: ServerAddress, link: LossyLink, report: Report, *, build: GameBuild = USUAL_BUILD
) -> None:
    """A new player makes an account in the game, buys the cheapest reward in the overlay, changes
    the quote there, and has the reward in the game afterwards. The server has never seen the player
    before. `report` gets a line per step."""
    async with signed_in(server, link, report, build=build) as game:
        await game.register()
        made = await game.ask(CreateAccount(account=_FORM), CreateAccountReply)
        if made.problems:
            raise ScenarioFailed("CreateAccount: refused")
        report("CreateAccount: made")
        await game.client.close()

    async with start_overlay(server, link, report, build=build) as page:
        await page.load_package()
        icons = await page.load_content()
        menu = await page.menu()
        await page.help()
        if menu.avatar not in icons:
            raise ScenarioFailed("menu: the avatar is not in the list of icons")
        await page.load_pictures([*menu.pictures, icons[menu.avatar]])
        bought = await _buy_cheapest(page, menu, report)
        await page.change_quote(_QUOTE)
        # The page would ask again only after a new start. Here it shows what is stored.
        after = await page.menu()
        if after.quote != _QUOTE or bought in after.rewards:
            raise ScenarioFailed("menu: the purchase or the new quote is not in it")

    async with signed_in(server, link, report, build=build) as game:
        await game.register()
        request = GetRewards(count=_MOST_ROWS, sort_expression="Code", culture_name=_CULTURE)
        rewards = (await game.ask(request, GetRewardsReply)).rewards
        # What the game looks at (EBOOT 1.0 0x4548c8).
        owned = [
            each.code
            for each in rewards
            if any(one.platform_code == _PLATFORM and one.purchased for one in each.platforms)
        ]
        if owned != [bought]:
            raise ScenarioFailed("GetRewards: not the one reward that was bought")
        report(f"GetRewards: the game has {bought}")
        await game.client.close()
    report("simulated: a player bought a reward in the overlay, and the game has it")


async def _buy_cheapest(page: OverlayPage, menu: Menu, report: Report) -> str:
    """The code of the reward. One for nothing is left out: the history has to show the price."""
    prices = ((price, code) for code, price in menu.rewards.items() if price)
    price, code = min(prices, default=(0, ""))
    if not code or price > menu.balance:
        raise ScenarioFailed(f"menu: no reward for {menu.balance} units")
    left = await page.buy(code)
    if left != menu.balance - price:
        raise ScenarioFailed(f"BuyReward: {left} units left, not {menu.balance - price}")
    report(f"BuyReward: {code} for {price} units, {left} left")
    if (await page.history()).get(code) != -price:
        raise ScenarioFailed("History: the purchase is not in it")
    return code


# Reading as the page does: by the exact name, a prefix included, and an empty element is absent.


def _parsed(what: str, data: bytes) -> minidom.Element:
    try:
        root = minidom.parseString(data).documentElement
    except ExpatError as error:
        raise ScenarioFailed(f"{what}: no XML that can be read: {error}") from None
    assert root is not None
    return root


def _all(parent: minidom.Element, *path: str) -> list[minidom.Element]:
    found = [parent]
    for name in path:
        found = [
            child
            for each in found
            for child in each.childNodes
            if isinstance(child, minidom.Element) and child.tagName == name
        ]
    return found


def _text(parent: minidom.Element, *path: str) -> str:
    """That of the first such element, or nothing."""
    for each in _all(parent, *path)[:1]:
        return "".join(node.data for node in each.childNodes if isinstance(node, minidom.Text))
    return ""


def _needed(what: str, parent: minidom.Element, *path: str) -> str:
    text = _text(parent, *path)
    if not text:
        name = "/".join((parent.tagName, *path))
        raise ScenarioFailed(f"{what}: {name} is empty or missing")
    return text


def _expect(what: str, parent: minidom.Element, *path: str, value: str) -> None:
    if _needed(what, parent, *path) != value:
        raise ScenarioFailed(f"{what}: {'/'.join(path)} is not {value}")


def _images(what: str, parent: minidom.Element) -> list[str]:
    """The paths of all pictures of a game, a reward or an action. The page shows the background."""
    path = ("ImagesLocalized", "ImageLocalized")
    found = _all(parent, *path)
    if not any(_text(each, "Code") == "background" for each in found):
        raise ScenarioFailed(f"{what}: {parent.tagName}/{'/'.join(path)} has no background")
    return [_needed(what, each, "Url") for each in found]


def _number(what: str, text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise ScenarioFailed(f"{what}: not a number where one is needed") from None


def _fault(data: bytes) -> str:
    """The reason in a refusal, which the page takes from after the colon."""
    try:
        root = minidom.parseString(data).documentElement
    except ExpatError:
        return ""
    return _text(root, "FaultDesc").partition(":")[2].strip() if root else ""


def make_invented_files(config: Config) -> None:
    """All that a server needs for `open_overlay`, in the folders of `config`. None of it is
    Ubisoft's, and the real overlay could not use it."""
    assert config.data is not None
    reward = {
        "code": INVENTED_REWARD,
        "name": "Invented Reward",
        "description": "Nobody can wear it.",
        "tokenCost": 10,
        "rewardTypeName": "Invented",
        "gameCode": _GAME,
        "image": "Games/ACB/rewards/invented.jpg",
    }
    action = {
        "code": "1",
        "name": "Invented Action",
        "description": "Nobody can do it.",
        "award": 10,
        "gameCode": _GAME,
        "image": "Games/ACB/actions/invented.jpg",
    }
    icon = "Games/ACB/profile/invented_s.png"
    icons = f'<icons><icon id="9" name="Invented" smallUrl="/{icon}" /></icons>'
    content = config.data / "content"
    catalog = {"rewards": [reward], "actions": [action]}
    files = {
        config.assets / "uplay" / "catalog.json": json.dumps(catalog),
        content / "UPlay10/Localized/en-us.xml": '<l><t name="Invented" text="Invented" /></l>',
        content / "Games/Common/iconList.xml": icons,
    }
    for name in (
        "Packages/1.0.1/Main.pkg",
        "Packages/1.0.1/Main.pkz.cpf",
        "Games/ACB/caroussel/UplayPanel.jpg",
        "Games/ACB/gameImg/logo.jpg",
        reward["image"],
        action["image"],
        icon,
    ):
        files[content / str(name)] = "invented"
    make_settings(config.assets)
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
