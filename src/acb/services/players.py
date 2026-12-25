"""Protocols 0x6C, 0x65 and 0x53: the statistics and the PSN identities of players."""

import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import ClassVar

from acb.log import EventLog, LimitByAddress, Who
from acb.messages import Moment
from acb.messages.common import VariantType
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    SendPlayerStatsReply,
    StatContainer,
    StatEntry,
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
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.services.stat_parts import EXPERIENCE, stat_part, write_policy
from acb.services.stored_players import check_claim, is_stored_player, may_log_lost
from acb.storage import Database, SinglePlayerValue, StorageError
from acb.storage.statistics import MOST_STATISTICS

_log = EventLog("statistics")

_NEGATIVE = 0x8000_0000  # the top bit of a value

# As in the Go server. The game asks for one player, three statistics and 27 parts.
_MOST_PLAYERS = 64
_MOST_QUERIES = 256
_MOST_PARTS = 256
_MOST_SENT = 64  # statistics after a match, of which our captures have two
# In the whole reply, which the Go server does not limit. Within the limits above a request of
# 16 KB asked for 245,760, and the server stood still for 3 seconds.
_MOST_PARTS_IN_ALL = 10_000

# Of each IP address, so many `statistics.no_place` are logged in this time. No player should ever
# cause one, and who does can go on for ever.
_MOST_NO_PLACE = 5
_NO_PLACE_SECONDS = 60.0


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
        self._no_place_events = LimitByAddress(
            _MOST_NO_PLACE, _log_no_place_left_out, _NO_PLACE_SECONDS
        )

    def tick(self, now: float) -> None:
        self._no_place_events.tick(now)

    def close(self) -> None:
        self._no_place_events.close()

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
            if is_stored_player(self._players, caller, "SendPlayerStats") and values:
                self._store_result(values, caller)
        except StorageError as error:
            if values:
                _log_lost(values, caller, error)
            raise
        return SendPlayerStatsReply()

    def _store_result(self, values: Mapping[tuple[int, int], int], caller: Caller) -> None:
        # One transaction, so that a result is stored exactly when the log says so.
        with self._database.transaction():
            left_out = self._statistics.record(caller.principal, values)
            total = self._statistics.value_of(caller.principal, EXPERIENCE, 1)
        self._log_no_place(len(left_out), caller, "SendPlayerStats")
        values = {key: value for key, value in values.items() if key not in left_out}
        if not values:
            return
        _log.info(
            "statistics.stored",
            "earned {experience} experience and now has {total}; {statistics} statistics with "
            "{parts} parts are stored",
            who=caller.who,
            statistics=_count_statistics(values),
            parts=len(values),
            experience=values.get((EXPERIENCE, 1), 0),
            total=total,
        )

    @handles(WritePlayerStats)
    def store_single_player(
        self, request: WritePlayerStats, caller: Caller
    ) -> WritePlayerStatsReply:
        """The report is the caller's, whatever its `pid` says. The game reads no reply."""
        if not is_stored_player(self._players, caller, "WritePlayerStats"):
            return WritePlayerStatsReply()
        check_claim(request.pid, caller, "WritePlayerStats")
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
            left_out = self._statistics.record_single_player(
                caller.principal, request.board_id, list(values.values())
            )
            self._log_no_place(left_out, caller, "WritePlayerStats")
            if left_out < len(values):
                _log.info(
                    "statistics.single_player_stored",
                    "{properties} single-player values of board {board} are stored",
                    who=caller.who,
                    board=request.board_id,
                    properties=len(values) - left_out,
                )
        return WritePlayerStatsReply()

    def _log_no_place(self, count: int, caller: Caller, call: str) -> None:
        if count and self._no_place_events.allows(caller.address[0], time.monotonic()):
            _log.warning(
                "statistics.no_place",
                "sent {count} new values with {call} that are not stored, as a player can have "
                "{limit} of them",
                who=caller.who,
                call=call,
                count=count,
                limit=MOST_STATISTICS,
            )

    def _container(
        self, name: str, queries: list[StatQuery], caller: Caller, now: Moment
    ) -> StatContainer:
        """Zeros for a name nobody has, and principal 0, which the client does not look up."""
        if name == caller.name:
            principal = caller.principal
        else:
            principal = self._players.principal_of(name) or 0
        entries = []
        for query in queries:
            parts = [
                stat_part(
                    query.statistic,
                    part,
                    self._statistics.value_of(principal, query.statistic, part & 0xFF),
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


def _log_no_place_left_out(address: str, count: int) -> None:
    _log.warning(
        "statistics.no_place_left_out",
        "sent new values that are not stored {count} more times",
        who=Who(address=address),
        count=count,
    )


def _count_statistics(values: Mapping[tuple[int, int], int]) -> int:
    return len({statistic for statistic, _ in values})


def _log_lost(values: Mapping[tuple[int, int], int], caller: Caller, error: StorageError) -> None:
    """Says what a player lost."""
    if may_log_lost(caller, "SendPlayerStats"):
        _log.error(
            "statistics.not_stored",
            "earned {experience} experience, which is lost, with {parts} parts of {statistics} "
            "statistics: the database cannot be used ({reason})",
            who=caller.who,
            statistics=_count_statistics(values),
            parts=len(values),
            experience=values.get((EXPERIENCE, 1), 0),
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
            if part.write_policy != write_policy(each.statistic):
                unexpected.append((each.statistic, part.part, part.write_policy))
            # Its other members are leftovers of the game's memory.
            value = part.value.int32 & 0xFFFF_FFFF
            if each.statistic == EXPERIENCE and value >= _NEGATIVE:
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
