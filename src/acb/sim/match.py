"""Two players share a match, and a third looks for it from outside, simulated.

The session calls and their order are those of our captures: the host creates, adds itself,
publishes its addresses and adds the guest, and a successor migrates, publishes, updates and removes
the old host (20260823-095535-rdv). What the third player does is ours, to see the match as a
stranger does. That `AbandonSession` does anything is not shown: the old host is out by then, and
the guest ends the session with its goodbye.

Everything is judged by what the clients are told, as the server may be another one. A failure is a
`ScenarioFailed` that names the call.
"""

from contextlib import AsyncExitStack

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
from acb.sim.client import ScenarioFailed
from acb.sim.link import LossyLink
from acb.sim.scenario import Player, Report, ServerAddress, signed_in

_TYPE = 1  # of every captured session key
_NOT_IN_A_SESSION = 1  # the query mode of 1.0 (docs/play-now-lifecycle.md)

# Both from capture 20260823-045319-rdv, a public match of mode 4, in the captured order. The mode
# is replaced by that of the match.
_SESSION = {
    SessionAttribute.IS_PRIVATE: 0,
    SessionAttribute.MAX_PUBLIC_SLOTS: 8,
    SessionAttribute.MAX_PRIVATE_SLOTS: 0,
    SessionAttribute.GAME_MODE: 4,
    SessionAttribute.CONSTANT_ONE: 1,
    SessionAttribute.SESSION_TYPE: 1,
    SessionAttribute.LANGUAGE: 1,
    SessionAttribute.OPAQUE_CALLER_VALUE_2: 0,
    SessionAttribute.MAP: 3484289820,
    SessionAttribute.LEVEL_BAND: 0,
    SessionAttribute.COUNTRY_INDEX: 17,
    SessionAttribute.OPAQUE_CALLER_VALUE: 3326214704,
    SessionAttribute.SESSION_FLAGS: 0,
}
_SEARCH = {
    SessionAttribute.MAX_CURRENT_SLOTS: 7,
    SessionAttribute.GAME_MODE: 4,
    SessionAttribute.CONSTANT_ONE: 1,
    SessionAttribute.SESSION_TYPE: 1,
    SessionAttribute.OPAQUE_CALLER_VALUE: 3326214704,
    SessionAttribute.COUNTRY_INDEX: 17,
    SessionAttribute.LANGUAGE: 1,
    SessionAttribute.LEVEL_BAND_MINIMUM: 0,
    SessionAttribute.LEVEL_BAND_MAXIMUM: 0,
    SessionAttribute.OPAQUE_CALLER_VALUE_2: 0,
}
# The two values of the captured updates.
_FLAGS_OF_THE_HOST = 3
_FLAGS_OF_THE_SUCCESSOR = 0


class Match:
    """One session, as its players and those who look for it should see it."""

    def __init__(self, key: SessionKey, host: Player, properties: dict[int, int]) -> None:
        self.key = key
        self.host = host
        self.players = [host]
        self.properties = properties  # without the counts

    @classmethod
    async def create(cls, host: Player, mode: int) -> "Match":
        """The host is in its session, and can be reached, only after the two calls that follow."""
        properties = {**_SESSION, SessionAttribute.GAME_MODE: mode}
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
        found = await search(seeker, self.properties[SessionAttribute.GAME_MODE])
        if len(found) != 1:
            raise ScenarioFailed(f"SearchSessions: {len(found)} sessions where 1 is expected")
        self.check(found[0], "SearchSessions")
        seeker.report(
            f"SearchSessions: session {self.key.session_id}, hosted by {self.host.name}, "
            f"players: {len(self.players)}"
        )
        return found[0]

    async def find_by_contact(self, seeker: Player, contact: Player) -> None:
        request = RetrieveGameSessionFromContact(session_type=_TYPE, names=[contact.name])
        contacts = (await seeker.ask(request, RetrieveGameSessionFromContactReply)).contacts
        call = "RetrieveGameSessionFromContact"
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

    async def _add(self, player: Player) -> None:
        request = AddParticipants(key=self.key, public_participants=[player.principal])
        await self.host.ask(request, AddParticipantsReply)

    async def _publish(self) -> None:
        await self.host.ask(RegisterUrls(urls=self.host.urls), RegisterUrlsReply)


def _listed(properties: dict[SessionAttribute, int]) -> list[SessionProperty]:
    return [SessionProperty(id=int(number), value=value) for number, value in properties.items()]


async def search(player: Player, mode: int) -> list[SessionSearchResult]:
    """A search of a player who is in no session."""
    parameters = _listed({**_SEARCH, SessionAttribute.GAME_MODE: mode})
    request = SearchSessions(type_id=_TYPE, query_mode=_NOT_IN_A_SESSION, parameters=parameters)
    return (await player.ask(request, SearchSessionsReply)).sessions


async def find_nothing(player: Player, mode: int) -> None:
    if found := await search(player, mode):
        raise ScenarioFailed(f"SearchSessions: {len(found)} sessions where none is expected")
    player.report("SearchSessions: nothing, as expected")


async def play_match(
    server: ServerAddress,
    links: tuple[LossyLink, LossyLink, LossyLink],
    report: Report,
    *,
    mode: int = 4,
    host_port: int = 15,
    names: tuple[str, str, str] = ("testplayer1", "testplayer2", "testplayer3"),
) -> None:
    """The host, the guest and the third player each have their link and their name. `host_port` is
    the virtual port of the host. Nobody else may have a public match of this mode on the server."""
    ports = host_port, 15, 15
    async with AsyncExitStack[bool | None]() as consoles:
        players = []
        for name, link, vport in zip(names, links, ports, strict=True):
            lines = _named(name, report)
            player = await consoles.enter_async_context(
                signed_in(server, link, lines, name, vport=vport)
            )
            await player.register()
            await player.download()
            players.append(player)
        host, guest, third = players

        await find_nothing(host, mode)
        match = await Match.create(host, mode)

        found = await match.find(guest)
        await match.introduce(guest, found)

        await match.seat(guest)
        await match.find(third)
        await match.find_by_contact(third, guest)

        await match.update(SessionAttribute.SESSION_FLAGS, _FLAGS_OF_THE_HOST)
        await match.find(third)

        await match.migrate(guest)
        await match.find(third)  # before the old host leaves by itself
        await match.abandon(host)
        await match.find(third)

        await _say_goodbye(guest)
        await find_nothing(third, mode)
        await _say_goodbye(host)
        await _say_goodbye(third)
    report(f"simulated: {host.name} and {guest.name} shared a match, and nothing is left of it")


async def _say_goodbye(player: Player) -> None:
    """Only the host is called, and only once. A call that comes again under its number is no second
    one, so a lost acknowledgement does not matter here. The Go server calls the host twice, once
    for each address it is asked about, so it does not pass."""
    for call in player.client.not_handed_out:
        raise ScenarioFailed(f"{type(call).__name__}: a call that {player.name} should not get")
    await player.client.close()


def _named(name: str, report: Report) -> Report:
    return lambda line: report(f"{name}: {line}")
