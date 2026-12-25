"""Protocols 0x6C, 0x65 and 0x53: the statistics and the PSN identities of players."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import ClassVar

from acb.log import EventLog, Who
from acb.messages import Moment
from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    SendPlayerStatsReply,
    StatContainer,
    StatEntry,
    StatPart,
    StatQuery,
    SubmittedStatistic,
)
from acb.messages.single_player_stats import WritePlayerStats, WritePlayerStatsReply
from acb.messages.sony_np import (
    LookupPrincipalIds,
    LookupPrincipalIdsReply,
    LookupSceNpIds,
    LookupSceNpIdsReply,
    SceNpId,
)
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import (
    ACCESS_DENIED,
    CallRefused,
    Service,
    handles,
    may_log_storage_failure,
)
from acb.storage import Database, SinglePlayerValue, StorageError

_log = EventLog("statistics")

_EXPERIENCE = 1
_NEGATIVE = 0x8000_0000  # the top bit of a value

# As in the Go server. The game asks for one player, three statistics and 27 parts.
_MOST_PLAYERS = 64
_MOST_QUERIES = 256
_MOST_PARTS = 256
_MOST_SENT = 64  # statistics after a match, of which our captures have two
# In the whole reply, which the Go server does not limit. Within the limits above a request of
# 16 KB asked for 245,760, and the server stood still for 3 seconds.
_MOST_PARTS_IN_ALL = 10_000


class PlayersService(Service):
    # As in the Go server: by its notes an error makes the game treat the end of the match as
    # a failure (docs/services.md). `ReadPlayerStats` is refused if storage fails: the game adds
    # its next match to what it is sent, so zeros would become permanent.
    if_unreadable: ClassVar[Mapping[type[Request], Reply]] = {
        SendPlayerStats: SendPlayerStatsReply(),
        WritePlayerStats: WritePlayerStatsReply(),
    }
    if_storage_fails = if_unreadable

    def __init__(self, database: Database) -> None:
        self._database = database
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
        # Without a name the request is about the caller.
        total = max(len(names), 1) * sum(len(query.parts) for query in queries)
        if total > _MOST_PARTS_IN_ALL:
            _log.warning(
                "statistics.too_many",
                "asks for statistics of {parts} parts in all",
                who=caller.who,
                parts=total,
            )
            raise CallRefused(ACCESS_DENIED)
        now = Moment.from_datetime(datetime.now(UTC))
        if not names:
            names = [caller.name or self._players.name_of(caller.principal) or "Player"]
        return ReadPlayerStatsReply(
            containers=[self._container(name, queries, caller, now) for name in names]
        )

    @handles(SendPlayerStats)
    def store_result(self, request: SendPlayerStats, caller: Caller) -> SendPlayerStatsReply:
        """A success also if nothing is stored, see `if_unreadable`."""
        sent = request.statistics
        if len(sent) > _MOST_SENT or any(len(each.parts) > _MOST_PARTS for each in sent):
            _log.warning(
                "statistics.result_too_long",
                "sent {statistics} statistics with {parts} parts after a match, which is more "
                "than the server stores",
                who=caller.who,
                statistics=len(sent),
                parts=sum(len(each.parts) for each in sent),
            )
            return SendPlayerStatsReply()
        values = _values(sent, caller)
        try:
            if self._is_stored_player(caller, "SendPlayerStats") and values:
                self._store_result(values, caller)
        except StorageError as error:
            if values:
                _log_lost(values, caller, error)
            raise
        return SendPlayerStatsReply()

    def _store_result(self, values: Mapping[tuple[int, int], int], caller: Caller) -> None:
        # One transaction, so that a result is stored exactly when the log says so.
        with self._database.transaction():
            self._statistics.record(caller.principal, values)
            total = self._statistics.of(caller.principal).get((_EXPERIENCE, 1), 0)
        _log.info(
            "statistics.stored",
            "earned {experience} experience and now has {total}; {statistics} statistics with "
            "{parts} parts are stored",
            who=caller.who,
            statistics=_count_statistics(values),
            parts=len(values),
            experience=values.get((_EXPERIENCE, 1), 0),
            total=total,
        )

    @handles(WritePlayerStats)
    def store_single_player(
        self, request: WritePlayerStats, caller: Caller
    ) -> WritePlayerStatsReply:
        """The report is the caller's, whatever its `pid` says. The game reads no reply."""
        if not self._is_stored_player(caller, "WritePlayerStats"):
            return WritePlayerStatsReply()
        if request.pid not in (0, caller.principal):
            _log.warning(
                "statistics.of_another",
                "sent a single-player report in the name of {claimed}, which counts as its own",
                who=caller.who,
                claimed=request.pid,
            )
        # By property, so the last of two equal ones counts.
        values = {
            each.property_id: SinglePlayerValue(
                property_id=each.property_id,
                value_int=each.value_int,
                value_text=each.value_string,
                value_real=each.value_float,
                type_value=each.type_value,
                write_policy=each.write_policy,
            )
            for each in request.stats
        }
        if values:
            self._statistics.record_single_player(
                caller.principal, request.board_id, list(values.values())
            )
            _log.info(
                "statistics.single_player_stored",
                "{properties} single-player values of board {board} are stored",
                who=caller.who,
                board=request.board_id,
                properties=len(values),
            )
        return WritePlayerStatsReply()

    def _is_stored_player(self, caller: Caller, call: str) -> bool:
        """False for Tracking, and for a connection that never signed in."""
        if self._players.has(caller.principal):
            return True
        _log.warning(
            "statistics.of_nobody",
            "sent {call}, but is no player that the server keeps, so nothing is stored",
            who=caller.who,
            call=call,
        )
        return False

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
            policy = _policy(query.statistic)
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

    @handles(LookupPrincipalIds)
    def principals(self, request: LookupPrincipalIds, caller: Caller) -> LookupPrincipalIdsReply:
        """The identities go back as they came, as the client looks its players up by them.

        One that nobody here has is left out: a friend who never played on this server.
        """
        found = {}
        for identity in request.npids:
            name = identity[:16].split(b"\0", 1)[0].decode("latin-1")
            if not name:
                continue
            own = caller.principal if name == caller.name else 0
            principal = own or self._players.principal_of(name)
            if principal:
                found[identity] = principal
        return LookupPrincipalIdsReply(pids=found)


def _policy(statistic: int) -> int:
    """What the client itself sends with a statistic: add to experience, replace the rest."""
    return 0 if statistic == _EXPERIENCE else 2


def _count_statistics(values: Mapping[tuple[int, int], int]) -> int:
    return len({statistic for statistic, _ in values})


def _log_lost(values: Mapping[tuple[int, int], int], caller: Caller, error: StorageError) -> None:
    """Says what a player lost, once in 10 seconds for each: a whole match ends at one time."""
    player = Who(player=caller.name, principal=caller.principal)

    def tell(count: int) -> None:
        _log.warning(
            "statistics.not_stored_left_out",
            "lost {count} more results of a match",
            who=player,
            count=count,
        )

    if may_log_storage_failure(caller.principal, tell):
        _log.error(
            "statistics.not_stored",
            "earned {experience} experience, which is lost, with {parts} parts of {statistics} "
            "statistics: the database cannot be used ({reason})",
            who=caller.who,
            statistics=_count_statistics(values),
            parts=len(values),
            experience=values.get((_EXPERIENCE, 1), 0),
            reason=str(error),
        )


def _values(sent: list[SubmittedStatistic], caller: Caller) -> dict[tuple[int, int], int]:
    """What can be stored of a result, by statistic and part. The last of two equal parts counts:
    the client appends to its list, and nobody found where it empties it."""
    values = {}
    unknown, unexpected, negative = [], [], []
    for each in sent:
        for part in each.parts:
            # Only an INT32 is known to be sent. A 0 for another would erase a total.
            if part.value.type_tag != VariantType.INT32:
                unknown.append((each.statistic, part.part, part.value.type_tag))
                continue
            if part.write_policy != _policy(each.statistic):
                unexpected.append((each.statistic, part.part, part.write_policy))
            # Its other members are leftovers of the game's memory.
            value = part.value.int32 & 0xFFFF_FFFF
            if each.statistic == _EXPERIENCE and value >= _NEGATIVE:
                # Added as it is, it would put the player at the maximum for good.
                negative.append((part.part, part.value.int32))
                continue
            values[each.statistic, part.part] = value
    # One event for each call, however many parts it has.
    if unknown:
        statistic, number, kind = unknown[0]
        _log.warning(
            "statistics.unknown_type",
            "sent {count} values of a type that the game never sends, which are not stored; the "
            "first is part {part} of statistic {statistic}, with type {type}",
            who=caller.who,
            count=len(unknown),
            statistic=statistic,
            part=number,
            type=kind,
        )
    if unexpected:
        statistic, number, policy = unexpected[0]
        _log.warning(
            "statistics.unexpected_policy",
            "sent {count} values with another write policy than expected; the first is part "
            "{part} of statistic {statistic}, with policy {policy}",
            who=caller.who,
            count=len(unexpected),
            statistic=statistic,
            part=number,
            policy=policy,
        )
    if negative:
        number, lost = negative[0]
        _log.warning(
            "statistics.negative_experience",
            "sent {count} negative values of experience, which are not added; the first is part "
            "{part}, with {value}",
            who=caller.who,
            count=len(negative),
            part=number,
            value=lost,
        )
    return values


def _number(value: int) -> StatValue:
    return StatValue(int32=_signed(value, 4), type_tag=VariantType.INT32)


def _signed(value: int, size: int) -> int:
    """The same bits as a signed number of `size` bytes, which is how the reply has them."""
    bits = 8 * size
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value
