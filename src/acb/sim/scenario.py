"""The way of the multiplayer program from its first request to its menu, simulated, and what a
player earns and finds again later.

The calls are those of our captures, and so is their order, except that Tracking signs in before the
player here, while in the captures either can be first. Each reply is checked for what the game is
known to need of it; the message classes have the evidence. A failure is a `ScenarioFailed` that
names the call.

What makes and reads `Progress` is ours. It has the calls of both game programs on one connection,
in no captured order.
"""

import asyncio
import http.client
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field, replace
from hashlib import sha1
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from acb.app import App
from acb.builds import v1_00
from acb.config import Config
from acb.formats import BadArchive, cxb, scimitar
from acb.log import LEVELS, Levels, LogSettings
from acb.messages import Url
from acb.messages.authentication import Login, LoginReply, RequestTicket, RequestTicketReply
from acb.messages.common import ResultRange, StatValue, VariantType
from acb.messages.contacts import (
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.news import (
    GetChannelsByTypes,
    GetChannelsByTypesReply,
    GetNewsHeaders,
    GetNewsHeadersReply,
    GetNewsMessages,
    GetNewsMessagesReply,
    NewsRecipient,
)
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.messages.player_stats import (
    LeaderboardBoard,
    ReadLeaderboardForPlayer,
    ReadLeaderboardForPlayerReply,
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    SendPlayerStatsReply,
    StatQuery,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.secure import RegisterEx, RegisterExReply
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    UbiAccount,
)
from acb.messages.ubi_news import GetNewsChannel, GetNewsChannelReply
from acb.messages.uplay_win import (
    Action,
    SetActionCompleted,
    SetActionCompletedReply,
    SetActionsCompleted,
    SetActionsCompletedReply,
)
from acb.prudp import Address
from acb.rmc import Reply, Request, is_error
from acb.sim.client import ScenarioFailed, SimulatedClient, Ticket
from acb.sim.link import LossyLink
from acb.wire import AnyValue

Report = Callable[[str], None]

_CONFIG_HOST = "onlineconfigservice.ubi.com"
_CONFIG_PATH = "/OnlineConfigService.svc/GetOnlineConfig"
#: The programs that ask for their settings, docs/bootstrap.md.
MULTIPLAYER = "1ebebc7e4d514f60a3f15f90029adf1e"
SINGLE_PLAYER = "d2f9d73de80e4e10971ff979e9d25649"
HTTP_LIMIT = 10.0  # seconds
_ARCHIVE = v1_00.BUILD.settings_archive
_CHANNEL_TYPE = 2  # of a `NewsRecipient`
_IDENTITY_SIZE = 36  # what the game copies of an identity, 0x13d4d50
# As many as the game asks for. Which ones is our choice: the reply only has to match.
_STATISTICS = [StatQuery(statistic=number, parts=list(range(1, 10))) for number in (1, 10, 11)]
# The statistic and the part of each. The second is the first ranked board (docs/leaderboards.md).
_EXPERIENCE = 1, 1
_SCORE = 11, 2
_ADD, _REPLACE = 0, 2  # the write policies that the game sends with them


@dataclass(frozen=True)
class ServerAddress:
    """Where the game's first request goes. The reply names the other ports."""

    host: str
    http_port: int = 80


@dataclass
class Player:
    """A signed-in player on the secure port."""

    client: SimulatedClient
    principal: int
    name: str
    report: Report
    #: Its addresses as a host publishes them, once it has registered: its own, and what the
    #: server saw of it.
    urls: list[Url] = field(default_factory=list)

    @property
    def url(self) -> Url:
        """Its own address, as it registers it."""
        host, port = self.client.address
        params = {"address": host, "port": str(port), "sid": str(self.client.vport)}
        return Url("prudp", params)

    async def ask[R: Reply](self, request: Request, kind: type[R]) -> R:
        return await _ask(self.client, request, kind)

    async def register(self, ticket: bytes | None = None) -> None:
        """A PSN ticket cannot be made here. Without one only a server that does not enforce them
        lets the player in."""
        login = AnyValue("SonyNPTicket", ticket or b"simulated, so this is no ticket")
        reply = await self.ask(RegisterEx(urls=[self.url], login_data=login), RegisterExReply)
        if is_error(reply.result) or not reply.connection_id:
            raise ScenarioFailed("RegisterEx: no connection id, so there is no NAT traversal")
        if not (reply.public_url.address and reply.public_url.port):
            raise ScenarioFailed("RegisterEx: a public URL without an address")
        if not reply.public_url.params.get("stream"):
            raise ScenarioFailed("RegisterEx: a public URL without a stream, which no peer reaches")
        identity = {"PID": str(self.principal), "RVCID": str(reply.connection_id)}
        own = {key: self.url.params[key] for key in ("address", "port")}
        public = reply.public_url
        self.urls = [Url("prudp", own | identity), Url(public.scheme, public.params | identity)]
        self.report("RegisterEx: registered")

    async def download(self) -> bytes:
        """The settings archive, first its size and then its contents."""
        listing = await self.ask(
            GetFileListOnGameStorage(min_elements=0, max_elements=50, name=_ARCHIVE),
            GetFileListOnGameStorageReply,
        )
        sizes = [file.size for file in listing.files if file.name == _ARCHIVE]
        if len(sizes) != 1 or not sizes[0]:
            raise ScenarioFailed("GetFileListOnGameStorage: the settings archive is not listed")
        self.report(f"GetFileListOnGameStorage: {sizes[0]} bytes to download")
        contents: bytes = (await self.ask(GetItem(name=_ARCHIVE), GetItemReply)).contents
        if len(contents) != sizes[0]:
            raise ScenarioFailed(f"GetItem: {len(contents)} bytes, but {sizes[0]} were listed")
        blocks = _unpacked_blocks(contents)
        digest = sha1(contents).hexdigest()
        self.report(f"GetItem: {len(contents)} bytes in {blocks} blocks, sha1 {digest}")
        return contents


def _unpacked_blocks(archive: bytes) -> int:
    """How many blocks the settings archive has, each of which can be unpacked.

    What the documents say is not checked, as the owner of a server may change them.
    """
    try:
        blocks = cxb.parse(archive)
        for _, block in blocks:
            scimitar.unpack(block)
    except BadArchive as error:
        raise ScenarioFailed(f"GetItem: the settings archive cannot be read: {error}") from None
    if not blocks:
        raise ScenarioFailed("GetItem: the settings archive is empty")
    return len(blocks)


async def reach_menu(
    server: ServerAddress, link: LossyLink, report: Report, name: str = "testplayer1"
) -> None:
    """Sign in, and make every call up to the multiplayer menu. `report` gets a line per step."""
    async with signed_in(server, link, report, name) as player:
        await player.register()
        await player.download()
        await player.ask(SetLocaleCode(locale_code="en-US"), SetLocaleCodeReply)
        report("SetLocaleCode: accepted")
        await _read_news(player)
        await _read_players(player)
        contacts = await player.ask(
            RetrieveGameSessionFromContact(session_type=1, names=["testplayer3"]),
            RetrieveGameSessionFromContactReply,
        )
        report(f"RetrieveGameSessionFromContact: {len(contacts.contacts)} in a session")
        await player.client.close()
    report(f"simulated: {name} reached the multiplayer menu")


async def _read_news(player: Player) -> None:
    channel = (await player.ask(GetNewsChannel(), GetNewsChannelReply)).channel
    player.report(f"GetNewsChannel: channel {channel.gathering.id}")
    maintenance = await player.ask(
        GetChannelsByTypes(types=["Maintenance"], range=ResultRange(offset=0, size=1)),
        GetChannelsByTypesReply,
    )
    if maintenance.channels:
        raise ScenarioFailed("GetChannelsByTypes: the server announces maintenance")
    player.report("GetChannelsByTypes: no maintenance")
    recipient = NewsRecipient(id=channel.gathering.id, recipient_type=_CHANNEL_TYPE)
    headers = (
        await player.ask(
            GetNewsHeaders(recipient=recipient, range=ResultRange(offset=0, size=10)),
            GetNewsHeadersReply,
        )
    ).headers
    player.report(f"GetNewsHeaders: {len(headers)} items")
    if not headers:
        return  # then the game does not ask for messages
    ids = [header.id for header in headers]
    messages = (await player.ask(GetNewsMessages(ids=ids), GetNewsMessagesReply)).messages
    if [message.id for message in messages] != ids:
        raise ScenarioFailed("GetNewsMessages: not the items that were asked for")
    if not all(message.text and message.body for message in messages):
        raise ScenarioFailed("GetNewsMessages: an item with an empty text")
    player.report(f"GetNewsMessages: {len(messages)} items")


async def _read_players(player: Player) -> None:
    request = ReadPlayerStats(queries=_STATISTICS, players=[player.name])
    containers = (await player.ask(request, ReadPlayerStatsReply)).containers
    shape = [
        (c.player_name, [(e.statistic, [p.part for p in e.parts]) for e in c.statistics])
        for c in containers
    ]
    if shape != [(player.name, [(query.statistic, query.parts) for query in _STATISTICS])]:
        raise ScenarioFailed("ReadPlayerStats: the reply does not mirror the request")
    if containers[0].principal != player.principal:
        raise ScenarioFailed("ReadPlayerStats: the statistics are of another player")
    player.report("ReadPlayerStats: as asked")
    pids = [player.principal]
    npids = (await player.ask(LookupSceNpIds(pids=pids), LookupSceNpIdsReply)).npids
    identity = npids.get(player.principal, b"")
    if len(identity) != _IDENTITY_SIZE or identity[:16].rstrip(b"\0") != player.name.encode():
        raise ScenarioFailed("LookupSceNpIds: not the identity of the player")
    player.report("LookupSceNpIds: the identity of the player")


@dataclass(frozen=True)
class Progress:
    """What the server says that a player has. It never tells the game how many units."""

    principal: int
    username: str  # of the Ubisoft account
    experience: int
    actions: frozenset[str]  # the codes of those that are completed
    rank: int  # on the board of the all-time score


async def make_progress(
    player: Player, form: UbiAccount, experience: int, score: int, action: str
) -> Progress:
    """A registered player without an account makes one, plays a match and completes an action."""
    if (await player.ask(GetAccount(), GetAccountReply)).exists:
        raise ScenarioFailed("GetAccount: there is an account already")
    player.report("GetAccount: none yet")
    made = await player.ask(CreateAccount(account=form), CreateAccountReply)
    if made.problems:
        codes = [problem.code for problem in made.problems]
        raise ScenarioFailed(f"CreateAccount: refused with the problems {codes}")
    player.report("CreateAccount: made")
    await report_match(player, experience, score)
    await report_action(player, action)
    return await read_progress(player)


async def report_match(player: Player, experience: int, score: int) -> None:
    """The result of a match that earned this much."""
    before = await _total(player, _EXPERIENCE)
    # As the game does: what the match earned, and the new total of the rest.
    total = await _total(player, _SCORE) + score
    result = [_submitted(_EXPERIENCE, experience, _ADD), _submitted(_SCORE, total, _REPLACE)]
    await player.ask(SendPlayerStats(statistics=result), SendPlayerStatsReply)
    player.report(f"SendPlayerStats: {experience} experience after {before}")
    now = await _total(player, _EXPERIENCE)
    if now != before + experience:
        raise ScenarioFailed(f"ReadPlayerStats: {now} experience, not {before + experience}")


async def report_action(player: Player, action: str) -> None:
    reply = await player.ask(SetActionCompleted(action_code=action), SetActionCompletedReply)
    if reply.action.code != action or not _is_completed(reply.action):
        raise ScenarioFailed("SetActionCompleted: not the action, completed")
    player.report(f"SetActionCompleted: action {action}")


async def read_progress(player: Player) -> Progress:
    """Changes nothing. A player without an account fails, and so does one who is on no board."""
    account = await player.ask(GetAccount(), GetAccountReply)
    if not account.exists:
        raise ScenarioFailed("GetAccount: there is no account")
    # The reply has every action there is. The game would name those that it knows of, which would
    # complete them.
    listed = await player.ask(SetActionsCompleted(action_codes=[]), SetActionsCompletedReply)
    statistic, part = _SCORE
    board = LeaderboardBoard(statistic=statistic, part=part)
    request = ReadLeaderboardForPlayer(board=board, player_name=player.name, count=1)
    rows = (await player.ask(request, ReadLeaderboardForPlayerReply)).rows
    if [row.player_name for row in rows] != [player.name]:
        raise ScenarioFailed("ReadLeaderboardForPlayer: not the one row of the player")
    progress = Progress(
        principal=player.principal,
        username=account.account.username,
        experience=await _total(player, _EXPERIENCE),
        actions=frozenset(each.code for each in listed.actions if _is_completed(each)),
        rank=rows[0].statistics[0].rank,
    )
    player.report(
        f"progress: {progress.experience} experience, rank {progress.rank}, "
        f"{len(progress.actions)} actions completed"
    )
    return progress


async def _total(player: Player, figure: tuple[int, int]) -> int:
    statistic, part = figure
    request = ReadPlayerStats(queries=[StatQuery(statistic=statistic, parts=[part])])
    containers = (await player.ask(request, ReadPlayerStatsReply)).containers
    total: int = containers[0].statistics[0].parts[0].value.int32
    return total


def _submitted(figure: tuple[int, int], value: int, policy: int) -> SubmittedStatistic:
    statistic, part = figure
    number = StatValue(int32=value, type_tag=VariantType.INT32)
    parts = [SubmittedPart(part=part, value=number, write_policy=policy)]
    return SubmittedStatistic(statistic=statistic, parts=parts)


def _is_completed(action: Action) -> bool:
    return any(platform.completed for platform in action.platforms)


@asynccontextmanager
async def signed_in(
    server: ServerAddress,
    link: LossyLink,
    report: Report,
    name: str = "testplayer1",
    *,
    vport: int = 15,
) -> AsyncIterator[Player]:
    """HTTP, then the login port, and a connection to the secure port, on the virtual port `vport`.
    In the end the console is gone without a word; `Player.client.close` before that says
    goodbye."""
    host, port = login_server(await asyncio.to_thread(online_config, server, MULTIPLAYER))
    report(f"HTTP: the login server is {host} port {port}")
    # 14 stays open beside the player's own port, as in the captures.
    telemetry = SimulatedClient(host, port, link, 14)
    try:
        await telemetry.connect()
        await _sign_in(telemetry, "Tracking")
        report("Login: Tracking, on virtual port 14")
        secure, ticket = await get_ticket(SimulatedClient(host, port, link, beside=telemetry), name)
        report(f"Login: {name} is {ticket.principal}, with a ticket for {secure[0]} {secure[1]}")
        client = SimulatedClient(*secure, link, vport)
        try:
            await client.connect(ticket)
            report("CONNECT: the secure server knows the ticket")
            yield Player(client, ticket.principal, name, report)
        finally:
            client.vanish()
    finally:
        telemetry.vanish()


async def get_ticket(client: SimulatedClient, name: str) -> tuple[Address, Ticket]:
    """The secure server's address and a ticket for it, for a player. `client` is a new one to the
    login port, and is gone afterwards."""
    try:
        await client.connect()
        login = await _sign_in(client, name)
        url = login.connection_url
        if not (url.address and url.port):
            raise ScenarioFailed("Login: no address of the secure server")
        reply = await _ask(
            client,
            RequestTicket(source_principal=login.principal, target_principal=url.pid),
            RequestTicketReply,
        )
        if is_error(reply.result):
            raise ScenarioFailed("RequestTicket: refused")
        ticket = Ticket.open(reply.ticket, login.principal)
        if ticket.target != url.pid:
            raise ScenarioFailed("RequestTicket: a ticket for another server")
        await client.close()
    finally:
        client.vanish()
    return (url.address, url.port), ticket


async def _sign_in(client: SimulatedClient, name: str) -> LoginReply:
    reply = await _ask(client, Login(username=name), LoginReply)
    if is_error(reply.result) or not reply.principal:
        raise ScenarioFailed(f"Login: {name} was refused")
    Ticket.open(reply.ticket, reply.principal)
    return reply


async def _ask[R: Reply](client: SimulatedClient, request: Request, kind: type[R]) -> R:
    reply = await client.call(request)
    if not isinstance(reply, kind):
        raise TypeError(f"{type(reply).__name__} is not {kind.__name__}")
    return reply


def online_config(server: ServerAddress, program: str) -> str:
    """The reply to the first request of a program, which is known by its number."""
    query = urlencode({"onlineConfigID": program, "target": "client", "psnTicket": "none"})
    connection = http.client.HTTPConnection(server.host, server.http_port, timeout=HTTP_LIMIT)
    try:
        with closing(connection):
            connection.request("GET", f"{_CONFIG_PATH}?{query}", headers={"Host": _CONFIG_HOST})
            response = connection.getresponse()
            body = response.read().decode("latin-1")
    except (OSError, http.client.HTTPException) as error:
        where = f"{server.host} port {server.http_port}"
        raise ScenarioFailed(f"HTTP: no answer from {where}: {error}") from None
    if response.status != 200:
        raise ScenarioFailed(f"HTTP: status {response.status}")
    return body


def config_value(config: str, name: str) -> str:
    """A setting in the reply, or nothing. The game looks for this very text, and knows no other
    JSON."""
    found = re.search(rf'"Name":"{re.escape(name)}","Values":\["([^"]*)"', config)
    return found[1] if found else ""


def login_server(config: str) -> Address:
    value = config_value(config, "SandboxUrlPS3")
    url = Url.parse(value) if ":/" in value else None
    if not (url and url.address and url.port):
        raise ScenarioFailed("HTTP: the reply does not name the login server")
    return url.address, url.port


async def simulate(
    server: ServerAddress | None,
    loss: float,
    seed: int,
    report: Report,
    *,
    players: int = 1,
    overlay: bool = False,
) -> None:
    """One player on the way to the menu, two who share a match, or one who buys something in the
    `overlay`, on a bad network: for each datagram that is lost, half of one is swapped and a
    quarter of one doubled. Without a `server` it starts one of its own, which leaves nothing
    behind. For the overlay it always does, with invented files."""
    # They are made from the parts above.
    from acb.sim.match import play_match
    from acb.sim.overlay import make_invented_files, open_overlay

    if overlay and (server or players != 1):
        raise ValueError("the overlay needs a server of its own and one player")

    def link(number: int) -> LossyLink:
        return LossyLink(loss, duplicate=loss / 4, reorder=loss / 2, seed=number)

    # The numbers of a match are of no other seed's match.
    links = [link(seed)] if players == 1 else [link(3 * seed + each) for each in range(3)]

    async def play(server: ServerAddress) -> None:
        if overlay:
            await open_overlay(server, links[0], report)
        elif players == 1:
            await reach_menu(server, links[0], report)
        else:
            one, two, three = links
            await play_match(server, (one, two, three), report)

    try:
        if server:
            await play(server)
            return
        with TemporaryDirectory(prefix="acb-simulate-") as folder:
            config = Config(
                login_port=0,
                secure_port=0,
                http_port=0,
                runs=Path(folder),
                data=None,
                ticket_trust="off",  # those of simulated players are signed by nobody
                logging=LogSettings(console=Levels(LEVELS["WARNING"])),
            )
            if overlay:
                assets, data = Path(folder, "assets"), Path(folder, "data")
                config = replace(config, assets=assets, data=data)
                make_invented_files(config)
            async with App(config) as own:
                await play(ServerAddress(config.address, own.http_port))
    finally:
        lost, carried = sum(each.lost for each in links), sum(each.carried for each in links)
        report(f"simulated network: {lost} of {carried} datagrams lost, seed {seed}")
