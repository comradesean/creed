"""The sessions, and who is in them.

What the captures show of their life is in research/notes/2026-12-24-session-measurements.md.
"""

import logging
import time
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field

from acb.builds import GameBuild
from acb.game.limits import LONGEST_WAIT, MOST_PLAYERS, MOST_PROPERTIES, MOST_WAITING
from acb.game.players import OnlinePlayer, OnlinePlayers
from acb.log import EventLog
from acb.messages import Url
from acb.messages.common import SessionAttribute, SessionKey, SessionProperty
from acb.messages.game_session import SessionSearchResult

_log = EventLog("matchmaking")

#: Never taken from a client. The query mode belongs to a search, and the server counts.
_NOT_STORED = frozenset(
    {
        SessionAttribute.QUERY_MODE,
        SessionAttribute.CURRENT_PUBLIC_SLOTS,
        SessionAttribute.CURRENT_PRIVATE_SLOTS,
    }
)

#: For what the host left out. The level bands are those of a search without a limit, and the
#: client logs a missing slot count (in 0x13aa0f4).
_DEFAULTS = {
    SessionAttribute.LEVEL_BAND_MINIMUM: 0,
    SessionAttribute.LEVEL_BAND_MAXIMUM: 6,
    SessionAttribute.MAX_PUBLIC_SLOTS: 0,
    SessionAttribute.MAX_PRIVATE_SLOTS: 0,
}

#: The client crashes when it reads a session without one of these (0x11afd0). It also looks for
#: 5, which `result` always has, and for 0x32, which it works out from 3 to 6 (0x13aa0f4).
_REQUIRED = frozenset(
    {
        SessionAttribute.MAP,
        SessionAttribute.LEVEL_BAND,
        SessionAttribute.LANGUAGE,
        SessionAttribute.CONSTANT_ONE,
        SessionAttribute.GAME_MODE,
        SessionAttribute.SESSION_TYPE,
    }
)


class UnknownSession(Exception):
    """No session has this key, or it cannot be described."""


class NotInSession(Exception):
    """The caller may not change a session that it is not in."""


class TooManyProperties(Exception):
    """The session would have more than `MOST_PROPERTIES`."""


class TooManyPlayers(Exception):
    """The session would have more than `MOST_PLAYERS`, whatever slots it says that it has."""


class SessionFull(Exception):
    def __init__(self, private: bool) -> None:
        super().__init__("no private slot is left" if private else "no public slot is left")
        self.private = private


@dataclass(eq=False)
class GameSession:
    """A match, or the lobby before it. The host counts as in it before it adds itself."""

    key: SessionKey
    build: GameBuild | None
    host: int | None  # None: waits for a successor
    urls: list[Url]
    properties: dict[int, int]  # without 0, 5 and 6
    public: list[int] = field(default_factory=list)
    private: list[int] = field(default_factory=list)
    #: By principal, a number that grows with each time anybody joins any session.
    joined: dict[int, int] = field(default_factory=dict, repr=False)
    #: Who hosted it last and when that player went. They count only while there is no host.
    left_by: int | None = None
    left_at: float = 0.0

    def __contains__(self, principal: int) -> bool:
        return principal == self.host or principal in self.public or principal in self.private

    @property
    def complete(self) -> bool:
        """Whether it may be handed to a client."""
        return self.host is not None and bool(self.urls) and self.properties.keys() >= _REQUIRED

    def may_be_told_to(self, build: GameBuild | None) -> bool:
        """Whether a client of this build may be told of it. Builds do not mix, and an unknown one
        does not match another unknown one."""
        return self.complete and build is not None and self.build == build

    def result(self) -> SessionSearchResult:
        """How a client is told of it. Only for a session that is complete."""
        if self.host is None:
            raise ValueError("a session without a host cannot be described")
        counted = {
            SessionAttribute.CURRENT_PUBLIC_SLOTS: len(self.public),
            SessionAttribute.CURRENT_PRIVATE_SLOTS: len(self.private),
        }
        return SessionSearchResult(
            key=self.key,
            host_principal=self.host,
            urls=list(self.urls),
            properties=[
                SessionProperty(id=int(number), value=value)
                for number, value in [*self.properties.items(), *counted.items()]
            ],
        )


@dataclass(frozen=True)
class Departure:
    """What changed when a player went."""

    ended: list[int]  # session ids, also of one that it had left before without a host
    left: list[int]


class Sessions:
    """`clock` tells how long a session waits for a new host, in seconds."""

    def __init__(self, players: OnlinePlayers, clock: Callable[[], float] = time.monotonic) -> None:
        self._players = players
        self._clock = clock
        self._sessions: dict[int, GameSession] = {}  # by id, so the oldest first
        self._last_id = 0
        self._joins = 0

    def __iter__(self) -> Iterator[GameSession]:
        """The oldest first. Sessions may end meanwhile."""
        return iter(list(self._sessions.values()))

    def __len__(self) -> int:
        return len(self._sessions)

    def players(self) -> int:
        """How many players are in a session. One in two of them counts once."""
        found: set[int] = set()
        for session in self._sessions.values():
            found.update(session.public, session.private)
            if session.host is not None:
                found.add(session.host)
        return len(found)

    def create(
        self,
        host: OnlinePlayer,
        build: GameBuild | None,
        type_id: int,
        properties: Iterable[SessionProperty],
    ) -> GameSession:
        """The host is not in either list until its `add`, which always follows. Counted here
        too, it would be there twice."""
        stored = _stored(properties)
        for number, value in _DEFAULTS.items():
            stored.setdefault(int(number), value)
        _check_size(stored)  # before anything changes
        self.drop(host.principal, "created another session")
        self._last_id += 1
        session = GameSession(
            key=SessionKey(type_id=type_id, session_id=self._last_id),
            build=build,
            host=host.principal,
            urls=_urls(host),
            properties=stored,
        )
        self._sessions[self._last_id] = session
        self._note_join(session, host.principal)
        mode, kind = _mode_and_type(session)
        _log.info(
            "session.created",
            "session {session} created: mode {mode}, type {type}",
            principal=host.principal,
            session=self._last_id,
            mode=mode,
            type=kind,
        )
        return session

    def update(self, key: SessionKey, caller: int, properties: Iterable[SessionProperty]) -> None:
        session = self._get(key)
        if caller not in session:
            raise NotInSession
        stored = _stored(properties)
        changed = session.properties | stored
        _check_size(changed)
        session.properties = changed
        if _log.enabled(logging.DEBUG):
            _log.debug(
                "session.updated",
                "session {session} updated: properties {properties}",
                principal=caller,
                session=key.session_id,
                properties=list(stored),  # their numbers
            )

    def add(self, key: SessionKey, caller: int, public: list[int], private: list[int]) -> None:
        """Only for a caller that is in the session, also if it names only itself. A stranger that
        joined by itself could take the session over and end it."""
        session = self._get(key)
        if caller not in session:
            raise NotInSession
        before = {*session.public, *session.private}
        online = [one for one in (*public, *private) if self._players.find(one) is not None]
        if len(before.union(online)) > MOST_PLAYERS:
            raise TooManyPlayers
        offline = 0
        for principals, slots, others in (
            (public, session.public, session.private),
            (private, session.private, session.public),
        ):
            for principal in principals:
                if self._players.find(principal) is None:
                    # It may have gone while the host was adding it, and nobody would remove it.
                    offline += 1
                    continue
                if principal in slots:
                    continue
                if principal in others:
                    others.remove(principal)
                else:
                    self._note_join(session, principal)
                slots.append(principal)
        joined = [one for one in (*session.public, *session.private) if one not in before]
        self._log_joined(session, caller, joined, offline)

    def _log_joined(
        self, session: GameSession, caller: int, joined: list[int], offline: int
    ) -> None:
        """One event for the whole request, and none if it changed nothing."""
        public, private = len(session.public), len(session.private)
        most_public, most_private = _slots(session)
        # More players than slots are let in: the host decides who plays.
        problem = offline > 0 or public > most_public or private > most_private
        if joined and not problem:
            _log.info(
                "session.joined",
                "session {session} joined by {principals}; now in it: {public} public and "
                "{private} private",
                principal=caller,
                session=session.key.session_id,
                principals=joined,
                public=public,
                private=private,
            )
        elif joined:
            _log.warning(
                "session.joined",
                "session {session} joined by {principals}, {offline} not online; slots taken: "
                "{public} of {public_slots} public and {private} of {private_slots} private",
                principal=caller,
                session=session.key.session_id,
                principals=joined,
                offline=offline,
                public=public,
                public_slots=most_public,
                private=private,
                private_slots=most_private,
            )
        elif problem:
            _log.warning(
                "session.nobody_joined",
                "session {session} joined by nobody new, {offline} not online; slots taken: "
                "{public} of {public_slots} public and {private} of {private_slots} private",
                principal=caller,
                session=session.key.session_id,
                offline=offline,
                public=public,
                public_slots=most_public,
                private=private,
                private_slots=most_private,
            )

    def remove(self, key: SessionKey, caller: int, principals: list[int]) -> None:
        session = self._find(key)
        if session is None:
            return
        if caller not in session:
            raise NotInSession
        self._take_out(session, principals, caller, "removed by a player of the session")

    def migrate(self, key: SessionKey, caller: OnlinePlayer) -> SessionKey:
        """The caller is the successor, and it asks before the old host leaves. So it is the host
        at once. A stranger gets the same reply, and nothing changes."""
        session = self._get(key)
        if caller.principal in session:
            self._take_over(session, caller.principal, "asked to be host")
            # Until it publishes its own. The old host's would lead to a player who is leaving.
            session.urls = _urls(caller)
        else:
            _log.warning(
                "session.not_taken_over",
                "is not in session {session} and does not become its host",
                principal=caller.principal,
                session=key.session_id,
            )
        return session.key

    def publish(self, caller: int, urls: list[Url]) -> GameSession | None:
        """The addresses come without a key. They are for the session that the caller hosts, or
        else for one without a host that it is in, which it then hosts."""
        session = self._hosted_by(caller)
        if session is None:
            waiting = [one for one in self if one.host is None and caller in one]
            session = _joined_last(caller, waiting)
        if session is not None:
            self._take_over(session, caller, "published its addresses")
            session.urls = list(urls)
        return session

    def leave(self, key: SessionKey, caller: int) -> None:
        session = self._find(key)
        if session is not None:
            self._take_out(session, [caller], caller, "asked to leave")

    def describe(self, key: SessionKey, build: GameBuild | None) -> GameSession:
        """A session that a client of this build may be told of and that has room."""
        session = self._get(key)
        # Another build is not even told that it is full.
        if not session.may_be_told_to(build):
            raise UnknownSession
        most_public, most_private = _slots(session)
        if len(session.public) >= most_public and len(session.private) >= most_private:
            # The request does not say which kind of slot it wants. A private session has only
            # private ones.
            raise SessionFull(private=most_private > 0 and most_public == 0)
        return session

    def with_player(self, principal: int) -> GameSession | None:
        """The one it hosts, or else the one it joined last. Any host can seat a player in its
        session, and that must not hide the player's own."""
        hosted = self._hosted_by(principal)
        if hosted is not None:
            return hosted
        return _joined_last(principal, [session for session in self if principal in session])

    def drop(self, principal: int, reason: str = "went offline") -> Departure:
        """Take a player out of every session. The reason is for the log."""
        before = set(self._sessions)
        mine = [session for session in self if principal in session]
        for session in mine:
            # The one before it may have ended this one.
            if session.key.session_id in self._sessions:
                self._take_out(session, [principal], principal, reason)
        return Departure(
            ended=sorted(before - self._sessions.keys()),
            left=[one.key.session_id for one in mine if one.key.session_id in self._sessions],
        )

    def tick(self) -> None:
        """End the sessions that waited too long for a new host. To be called again and again."""
        now = self._clock()
        for session in self:
            if session.host is None and now - session.left_at >= LONGEST_WAIT:
                self._end(session, "nobody took it over")

    def _hosted_by(self, principal: int) -> GameSession | None:
        return _joined_last(principal, [session for session in self if session.host == principal])

    def _find(self, key: SessionKey) -> GameSession | None:
        session = self._sessions.get(key.session_id)
        return session if session is not None and session.key == key else None

    def _get(self, key: SessionKey) -> GameSession:
        session = self._find(key)
        if session is None:
            raise UnknownSession
        return session

    def _note_join(self, session: GameSession, principal: int) -> None:
        self._joins += 1
        session.joined[principal] = self._joins

    def _take_over(self, session: GameSession, principal: int, reason: str) -> None:
        """A player hosts one session only, so it leaves the other. Else two players who hand
        each new session on would fill the server."""
        if session.host == principal:
            return
        other = self._hosted_by(principal)
        previous = session.left_by if session.host is None else session.host
        # First, or this one could end as what the player left before.
        session.host = principal
        mode, kind = _mode_and_type(session)
        _log.info(
            "session.taken_over",
            "session {session} (mode {mode}, type {type}) taken over from {previous}: {reason}",
            principal=principal,
            session=session.key.session_id,
            mode=mode,
            type=kind,
            previous=previous,
            reason=reason,
        )
        if other is not None:
            self._take_out(other, [principal], principal, "took over another session")

    def _take_out(
        self, session: GameSession, principals: Collection[int], actor: int, reason: str
    ) -> None:
        """The one way out of a session. `actor` is whose doing it is, for the log.

        Without its host it waits for one of the others to take over, and nobody is told of it
        meanwhile. It ends with its last player, or when nobody took it over in time.
        """
        gone = [one for one in dict.fromkeys(principals) if one in session]
        session.public[:] = [one for one in session.public if one not in principals]
        session.private[:] = [one for one in session.private if one not in principals]
        for principal in principals:
            session.joined.pop(principal, None)
        host = session.host
        if host in principals:
            session.host = None
            session.urls = []
        empty = session.host is None and not session.public and not session.private
        if gone:
            _log_left(session, gone, actor, reason, waits=session.host is None and not empty)
        if empty:
            self._end(session, "its last player went")
        elif host is not None and session.host is None:
            self._note_left(session, host)

    def _note_left(self, session: GameSession, host: int) -> None:
        """A player leaves only one session behind without a host. Else one who makes a session,
        seats somebody and makes the next would fill the server."""
        for other in self:
            if other.host is None and other.left_by == host and other is not session:
                self._end(other, "its host left another one")
        session.left_by, session.left_at = host, self._clock()
        waiting = [one for one in self if one.host is None]
        if len(waiting) > MOST_WAITING:
            self._end(min(waiting, key=lambda one: one.left_at), "too many waited for a new host")

    def _end(self, session: GameSession, reason: str) -> None:
        del self._sessions[session.key.session_id]
        mode, kind = _mode_and_type(session)
        _log.info(
            "session.ended",
            "session {session} (mode {mode}, type {type}) ended: {reason}",
            session=session.key.session_id,
            mode=mode,
            type=kind,
            reason=reason,
        )


def _log_left(
    session: GameSession, principals: list[int], actor: int, reason: str, *, waits: bool
) -> None:
    if waits:
        _log.info(
            "session.left",
            "session {session} left by {principals}: {reason}; it waits for a new host",
            principal=actor,
            session=session.key.session_id,
            principals=principals,
            reason=reason,
            waits=True,
        )
    else:
        _log.info(
            "session.left",
            "session {session} left by {principals}: {reason}",
            principal=actor,
            session=session.key.session_id,
            principals=principals,
            reason=reason,
            waits=False,
        )


def _stored(properties: Iterable[SessionProperty]) -> dict[int, int]:
    return {each.id: each.value for each in properties if each.id not in _NOT_STORED}


def _check_size(properties: dict[int, int]) -> None:
    if len(properties) > MOST_PROPERTIES:
        raise TooManyProperties


def _mode_and_type(session: GameSession) -> tuple[int | None, int | None]:
    """For the log. A host may have left them out."""
    properties = session.properties
    return (
        properties.get(SessionAttribute.GAME_MODE),
        properties.get(SessionAttribute.SESSION_TYPE),
    )


def _slots(session: GameSession) -> tuple[int, int]:
    """How many public and private slots there are."""
    properties = session.properties
    return (
        properties[SessionAttribute.MAX_PUBLIC_SLOTS],
        properties[SessionAttribute.MAX_PRIVATE_SLOTS],
    )


def _urls(player: OnlinePlayer) -> list[Url]:
    return [*player.urls, player.public_url]


def _joined_last(principal: int, sessions: Iterable[GameSession]) -> GameSession | None:
    return max(sessions, key=lambda session: session.joined[principal], default=None)
