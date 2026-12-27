"""Two players share a match, and a third looks for it from outside, simulated.

The session calls and their order are those of our captures: the host creates, adds itself,
publishes its addresses and adds the guest, and a successor migrates, publishes, updates and removes
the old host (20260823-095535-rdv). What the third player does is ours, to see the match as a
stranger does. That `AbandonSession` does anything is not shown: the old host is out by then, and
the guest ends the session with its goodbye.

Everything is judged by what the clients are told, as the server may be another one. A failure is a
`ScenarioFailed` that names the call.

A match of version 1.05 also has what its logs show: the host goes on searching while it waits, and
both players report the start and the end of the match and send its result. In which order the last
two come is not known. `play_both` has players of both versions on one server, which is ours.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from acb.builds import GameBuild
from acb.builds.all import ALL_BUILDS
from acb.messages import Moment
from acb.messages.common import SessionAttribute, SessionKey, SessionProperty
from acb.messages.contacts import (
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)
from acb.messages.game_session import (
    AbandonSession,
    AbandonSessionReply,
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
    MigrateSession,
    MigrateSessionReply,
    RegisterUrls,
    RegisterUrlsReply,
    RemoveParticipants,
    RemoveParticipantsReply,
    SearchSessions,
    SearchSessionsReply,
    SessionSearchResult,
    UpdateSession,
    UpdateSessionReply,
)
from acb.messages.nat_traversal import (
    InitiateProbe,
    RequestProbeInitiation,
    RequestProbeInitiationReply,
)
from acb.messages.virgin import SendInformation, SendInformationReply
from acb.sim.behaviour import USUAL_BUILD, Outcome, without_content
from acb.sim.client import ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.scenario import (
    Player,
    Report,
    ServerAddress,
    read_experience,
    report_match,
    signed_in,
)

_TYPE = 1  # of every captured session key

# The two values of the captured updates.
_FLAGS_OF_THE_HOST = 3
_FLAGS_OF_THE_SUCCESSOR = 0

# What the host and the guest get out of a match.
_OUTCOMES = Outcome(experience=900, score=3450, kills=2), Outcome(experience=300, score=500)

type Links = tuple[LossyLink, LossyLink, LossyLink]


class Match:
    """One session, as its players and those who look for it should see it."""

    def __init__(self, key: SessionKey, host: Player, properties: dict[int, int]) -> None:
        self.key = key
        self.host = host
        self.players = [host]
        self.properties = properties  # without the counts
        self.mode = properties[SessionAttribute.GAME_MODE]
        self._begun = Moment(0)

    @classmethod
    async def create(cls, host: Player, mode: int) -> "Match":
        """The host is in its session, and can be reached, only after the two calls that follow."""
        properties = {**host.behaviour.session, SessionAttribute.GAME_MODE: mode}
        request = CreateSession(type_id=_TYPE, properties=_listed(properties))
        key = (await host.ask(request, CreateSessionReply)).key
        if key.type_id != _TYPE or not key.session_id:
            raise ScenarioFailed("CreateSession: not the key of a session")
        match = cls(key, host, {int(number): value for number, value in properties.items()})
        await match._add(host)
        await match._publish()
        host.report(f"CreateSession: session {key.session_id}, hosted and published")
        return match

    async def introduce(self, guest: Player, found: SessionSearchResult) -> None:
        """The guest asks to be introduced to the host that it found."""
        await guest.ask(RequestProbeInitiation(target_urls=found.urls), RequestProbeInitiationReply)
        probe = await self.host.client.next_call(InitiateProbe)
        if probe.url != guest.url:
            raise ScenarioFailed("InitiateProbe: the host is not told the address of the guest")
        self.host.report("InitiateProbe: the host is told where the guest is")

    async def seat(self, guest: Player) -> None:
        await self._add(guest)
        self.players.append(guest)
        self.host.report(f"AddParticipants: {guest.name} is in the session")

    async def update(self, number: SessionAttribute, value: int) -> None:
        request = UpdateSession(key=self.key, properties=_listed({number: value}))
        await self.host.ask(request, UpdateSessionReply)
        self.properties[number] = value
        self.host.report(f"UpdateSession: property {number:#x} is {value}")

    async def begin(self) -> None:
        """Each player reports it, if the version does."""
        self._begun = Moment.from_datetime(datetime.now(UTC))
        for player in self._reporters():
            await self._send_report(player, end=Moment(0), outcome=Outcome(0, 0))
            player.report("SendInformation: the match has begun")

    async def end(self) -> None:
        """The second report and the result. The game would leave the second report out if the
        first had no reply yet."""
        now = Moment.from_datetime(datetime.now(UTC))
        for player, outcome in zip(self._reporters(), _OUTCOMES, strict=False):
            await self._send_report(player, end=now, outcome=outcome)
            player.report("SendInformation: the match has ended")
            await report_match(player, outcome, self.mode)

    def _reporters(self) -> list[Player]:
        return [player for player in self.players if player.behaviour.reports_matches]

    async def _send_report(self, player: Player, *, end: Moment, outcome: Outcome) -> None:
        request = SendInformation(
            pid=player.principal,
            session_id=self.key.session_id,
            begin=self._begun,
            end=end,
            host=player is self.host,
            unique_player_max=len(self.players),
            game_mode=self.mode,
            score=outcome.score,
            kill_number=outcome.kills,
        )
        await player.ask(request, SendInformationReply)

    async def migrate(self, successor: Player) -> None:
        """The successor asks and removes the old host, which has yet to `abandon` the session."""
        old = self.host
        reply = await successor.ask(MigrateSession(key=self.key), MigrateSessionReply)
        if reply.key != self.key:
            raise ScenarioFailed("MigrateSession: the key of another session")
        self.host = successor
        await self._publish()
        successor.report(f"MigrateSession: hosted by {successor.name}, and published")
        await self.update(SessionAttribute.SESSION_FLAGS, _FLAGS_OF_THE_SUCCESSOR)
        remove = RemoveParticipants(key=self.key, participants=[old.principal])
        await successor.ask(remove, RemoveParticipantsReply)
        self.players.remove(old)
        successor.report(f"RemoveParticipants: {old.name} is out of the session")

    async def abandon(self, player: Player) -> None:
        """What a player does who was removed. It changes nothing for the others."""
        await player.ask(AbandonSession(key=self.key), AbandonSessionReply)
        player.report("AbandonSession: left")

    async def find(self, seeker: Player) -> SessionSearchResult:
        """A search that must find this session, as it is now, and nothing else."""
        found = await search(seeker, self.mode)
        if len(found) != 1:
            raise ScenarioFailed(f"SearchSessions: {len(found)} sessions where 1 is expected")
        self.check(found[0], "SearchSessions")
        seeker.report(
            f"SearchSessions: session {self.key.session_id}, hosted by {self.host.name}, "
            f"players: {len(self.players)}"
        )
        return found[0]

    async def look(self, stranger: Player) -> None:
        """A search from outside. A console of another version must not find the session."""
        if self._is_for(stranger):
            await self.find(stranger)
        else:
            await find_nothing(stranger, self.mode)

    async def find_by_contact(self, seeker: Player, contact: Player) -> None:
        """It must be told to a console of the same version, and to no other."""
        request = RetrieveGameSessionFromContact(session_type=_TYPE, names=[contact.name])
        contacts = (await seeker.ask(request, RetrieveGameSessionFromContactReply)).contacts
        call = "RetrieveGameSessionFromContact"
        if not self._is_for(seeker):
            if contacts:
                raise ScenarioFailed(f"{call}: a session of another version")
            seeker.report(f"{call}: nothing, as expected")
            return
        if [(one.name, one.principal, one.has_session) for one in contacts] != [
            (contact.name, contact.principal, True)
        ]:
            raise ScenarioFailed(f"{call}: not the one contact that was asked for, in a session")
        self.check(contacts[0].session, call)
        seeker.report(f"{call}: {contact.name} is in session {self.key.session_id}")

    def check(self, found: SessionSearchResult, call: str) -> None:
        """Whether a client is told all that it reads, and nothing that is out of date. A session
        without one of its properties crashes the game (0x11afd0)."""
        if found.key != self.key:
            raise ScenarioFailed(f"{call}: another session")
        if found.host_principal != self.host.principal:
            raise ScenarioFailed(f"{call}: the session has another host")
        if found.urls != self.host.urls:
            raise ScenarioFailed(f"{call}: not the addresses that the host published")
        expected = self.properties | {
            SessionAttribute.CURRENT_PUBLIC_SLOTS: len(self.players),
            SessionAttribute.CURRENT_PRIVATE_SLOTS: 0,
        }
        told = {each.id: each.value for each in found.properties}
        if len(told) != len(found.properties):
            raise ScenarioFailed(f"{call}: a property comes twice")
        for number, value in expected.items():
            if number not in told:
                raise ScenarioFailed(f"{call}: property {number:#x} is missing")
            if told[number] != value:
                raise ScenarioFailed(f"{call}: property {number:#x} is {told[number]}, not {value}")

    def _is_for(self, player: Player) -> bool:
        return player.client.build is self.host.client.build

    async def _add(self, player: Player) -> None:
        request = AddParticipants(key=self.key, public_participants=[player.principal])
        await self.host.ask(request, AddParticipantsReply)

    async def _publish(self) -> None:
        await self.host.ask(RegisterUrls(urls=self.host.urls), RegisterUrlsReply)


def _listed(properties: dict[SessionAttribute, int]) -> list[SessionProperty]:
    return [SessionProperty(id=int(number), value=value) for number, value in properties.items()]


async def search(player: Player, mode: int, *, hosting: bool = False) -> list[SessionSearchResult]:
    """The searches of a player who is in no session, or of a host who waits, up to the first that
    finds something."""
    behaviour = player.behaviour
    burst = behaviour.waiting if hosting else behaviour.looking
    if burst is None:
        raise ValueError(f"no host of version {player.client.build.name} searches here")
    parameters = _listed({**behaviour.search, **burst.also, SessionAttribute.GAME_MODE: mode})
    request = SearchSessions(type_id=_TYPE, query_mode=burst.query_mode, parameters=parameters)
    for _ in range(burst.searches):
        if found := (await player.ask(request, SearchSessionsReply)).sessions:
            return found
    return []


async def find_nothing(player: Player, mode: int, *, hosting: bool = False) -> None:
    if found := await search(player, mode, hosting=hosting):
        raise ScenarioFailed(f"SearchSessions: {len(found)} sessions where none is expected")
    player.report("SearchSessions: nothing, as expected")


async def play_match(
    server: ServerAddress,
    links: Links,
    report: Report,
    *,
    build: GameBuild = USUAL_BUILD,
    mode: int = 4,
    host_port: int = 15,
    names: tuple[str, str, str] = ("testplayer1", "testplayer2", "testplayer3"),
) -> None:
    """The host, the guest and the third player each have their link and their name. `host_port` is
    the virtual port of the host. Nobody else may have a public match of this mode and version on
    the server."""
    async with (
        _at_the_lobby(server, links[0], report, names[0], build, host_port) as host,
        _at_the_lobby(server, links[1], report, names[1], build) as guest,
        _at_the_lobby(server, links[2], report, names[2], build) as third,
    ):
        await _share_match(host, guest, third, mode)
        await _say_goodbye(host)
        await _say_goodbye(third)
    report(f"simulated: {host.name} and {guest.name} shared a match, and nothing is left of it")


async def play_both(
    server: ServerAddress,
    links: Links,
    report: Report,
    *,
    mode: int = 4,
    names: tuple[str, str, str] = ("testplayer1", "testplayer2", "testplayer3"),
) -> None:
    """Two players of version 1.05 share a match, and the third has 1.0 and sees nothing of it. Then
    the third hosts, and the first sees nothing of that. In the end the first plays 1.0, and has
    the experience of the match.

    1.0 has no downloadable content, so a player who has chosen some never finds its sessions. That
    the version alone is enough is shown by the first player's search without any."""
    old, new = ALL_BUILDS
    async with (
        _at_the_lobby(server, links[0], report, names[0], new) as host,
        _at_the_lobby(server, links[1], report, names[1], new) as guest,
        _at_the_lobby(server, links[2], report, names[2], old) as third,
    ):
        await _share_match(host, guest, third, mode)
        host.behaviour = without_content(host.behaviour)
        await Match.create(third, mode)
        await find_nothing(host, mode)
        earned = await read_experience(host)
        await _say_goodbye(host)
        await _say_goodbye(third)
    async with _at_the_lobby(server, links[0], report, names[0], old) as again:
        kept = await read_experience(again)
        if kept != earned:
            raise ScenarioFailed(f"ReadPlayerStats: {kept} experience in {old.name}, not {earned}")
        again.report(f"ReadPlayerStats: {kept} experience, also in version {old.name}")
        await _say_goodbye(again)
    report(f"simulated: {old.name} and {new.name} have matches apart and share the progress")


@asynccontextmanager
async def _at_the_lobby(
    server: ServerAddress,
    link: LossyLink,
    report: Report,
    name: str,
    build: GameBuild,
    vport: int = 15,
) -> AsyncIterator[Player]:
    """A console that has registered and said its version."""
    lines = _named(name, report)
    async with signed_in(server, link, lines, name, vport=vport, build=build) as player:
        await player.register()
        await player.download()
        yield player


async def _share_match(host: Player, guest: Player, third: Player, mode: int) -> None:
    """In the end the guest has left the server, and the others are in no session."""
    await find_nothing(host, mode)
    match = await Match.create(host, mode)
    if host.behaviour.waiting:
        await find_nothing(host, mode, hosting=True)

    found = await match.find(guest)
    await match.introduce(guest, found)

    await match.seat(guest)
    await match.look(third)
    await match.find_by_contact(third, guest)

    await match.update(SessionAttribute.SESSION_FLAGS, _FLAGS_OF_THE_HOST)
    await match.look(third)
    await match.begin()
    await match.end()

    await match.migrate(guest)
    await match.look(third)  # before the old host leaves by itself
    await match.abandon(host)
    await match.look(third)

    await _say_goodbye(guest)
    await find_nothing(third, mode)


async def _say_goodbye(player: Player) -> None:
    """Only the host is called, and only once. A call that comes again under its number is no second
    one, so a lost acknowledgement does not matter here. The Go server calls the host twice, once
    for each address it is asked about, so it does not pass."""
    for call in player.client.not_handed_out:
        raise ScenarioFailed(f"{type(call).__name__}: a call that {player.name} should not get")
    await player.client.close()


def _named(name: str, report: Report) -> Report:
    return lambda line: report(f"{name}: {line}")
