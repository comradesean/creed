"""Protocols 0x6C and 0x53: the statistics and the PSN identities of players."""

from datetime import UTC, datetime

from acb.messages import Moment
from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    StatContainer,
    StatEntry,
    StatPart,
    StatQuery,
)
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply, SceNpId
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.storage import Database

_EXPERIENCE = 1

# As in the Go server. The game asks for one player, three statistics and 27 parts.
_MOST_PLAYERS = 64
_MOST_QUERIES = 256
_MOST_PARTS = 256


class PlayersService(Service):
    def __init__(self, database: Database) -> None:
        self._players = database.players
        self._statistics = database.statistics

    @handles(ReadPlayerStats)
    def read_statistics(self, request: ReadPlayerStats, caller: Caller) -> ReadPlayerStatsReply:
        """The reply has the shape of the request: with less, the client reads past the end."""
        queries, names = request.queries, request.players
        if (
            len(names) > _MOST_PLAYERS
            or len(queries) > _MOST_QUERIES
            or any(len(query.parts) > _MOST_PARTS for query in queries)
        ):
            raise CallRefused(ACCESS_DENIED)
        now = Moment.from_datetime(datetime.now(UTC))
        names = names or [caller.name or "Player"]
        return ReadPlayerStatsReply(
            containers=[self._container(name, queries, caller, now) for name in names]
        )

    def _container(
        self, name: str, queries: list[StatQuery], caller: Caller, now: Moment
    ) -> StatContainer:
        """Zeros for a name nobody has, and principal 0, which the client does not look up."""
        if name == caller.name:
            principal = caller.principal
        else:
            principal = self._players.principal_of(name) or 0
        recorded = self._statistics.of(principal)
        entries = []
        for query in queries:
            # What the client itself sends with these: add to experience, replace the rest.
            policy = 0 if query.statistic == _EXPERIENCE else 2
            parts = [
                StatPart(
                    part=_signed(part, 1),
                    value=_number(recorded.get((query.statistic, part & 0xFF), 0)),
                    write_policy=policy,
                    value2=_number(0),
                    value3=_number(0),
                )
                for part in query.parts
            ]
            entries.append(StatEntry(statistic=query.statistic, parts=parts, updated=now))
        return StatContainer(principal=principal, player_name=name, statistics=entries)

    @handles(LookupSceNpIds)
    def identities(self, request: LookupSceNpIds, caller: Caller) -> LookupSceNpIdsReply:
        """For a principal that is left out the client uses an empty identity."""
        found = {}
        for principal in request.pids:
            name = self._players.name_of(principal)
            if name is None and principal == caller.principal:
                name = caller.name
            if name:
                block = name.encode("latin-1")[:16].ljust(16, b"\0")
                found[principal] = SceNpId(name=block).encode()
        return LookupSceNpIdsReply(npids=found)


def _number(value: int) -> StatValue:
    return StatValue(int32=_signed(value, 4), type_tag=VariantType.INT32)


def _signed(value: int, size: int) -> int:
    """The same bits as a signed number of `size` bytes, which is how the reply has them."""
    bits = 8 * size
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value
