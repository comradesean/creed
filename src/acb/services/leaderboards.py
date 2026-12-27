"""Protocol 0x6C, methods 4 to 6: the multiplayer leaderboards.

The game checks nothing here. A row without a column of its board crashes it, and a `board_total`
that is too low leaves its screen waiting for ever. docs/leaderboards.md has the reasons.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from acb.log import EventLog
from acb.messages import Moment
from acb.messages.player_stats import (
    LeaderboardBoard,
    ReadLeaderboardByNames,
    ReadLeaderboardByNamesReply,
    ReadLeaderboardByRange,
    ReadLeaderboardByRangeReply,
    ReadLeaderboardForPlayer,
    ReadLeaderboardForPlayerReply,
    StatContainer,
    StatEntry,
)
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import (
    ACCESS_DENIED,
    CallRefused,
    Service,
    handles,
)
from acb.services.stat_parts import stat_part
from acb.services.storage_failures import StorageFailures
from acb.storage import Leaderboards, Standing, StorageError, board_columns

_log = EventLog("statistics")

# As in the Go server. The game asks for 20 or 30 rows, and for one board.
_MOST_ROWS = 256
_MOST_QUERIES = 256
_MOST_NAMES = 256
_HIGHEST_PART = 255  # one byte in the reply

_PAGE = 10  # the rows that the screen shows at once
_ABOVE = 10  # the least ranks above the player for the ME button, as in the game's own requests
_ADDED_BY_ME = 20  # what the ME button adds to the size of its page: mp 01.05 0x265508


class LeaderboardsService(Service):
    # For an error the game says that the server is not available. An empty list is safe,
    # but not for the ME button: see `for_player`.
    if_storage_fails: ClassVar[Mapping[type[Request], Reply]] = {
        ReadLeaderboardByRange: ReadLeaderboardByRangeReply(),
        ReadLeaderboardForPlayer: ReadLeaderboardForPlayerReply(),
        ReadLeaderboardByNames: ReadLeaderboardByNamesReply(),
    }

    def __init__(self, leaderboards: Leaderboards, failures: StorageFailures) -> None:
        self._leaderboards = leaderboards
        self._failures = failures

    @handles(ReadLeaderboardByRange)
    def by_range(
        self, request: ReadLeaderboardByRange, caller: Caller
    ) -> ReadLeaderboardByRangeReply:
        """The WORLDWIDE filter."""
        _refuse_more(request.count, _MOST_ROWS)
        board = self._board(request.board)
        start = max(request.first_rank, 1) - 1
        rows = _rows(request.board, board[start : start + request.count])
        return ReadLeaderboardByRangeReply(rows=rows, board_total=len(board))

    @handles(ReadLeaderboardForPlayer)
    def for_player(
        self, request: ReadLeaderboardForPlayer, caller: Caller
    ) -> ReadLeaderboardForPlayerReply:
        """The player's own row, which every screen asks for first, or the ME button."""
        _refuse_more(request.count, _MOST_ROWS)
        name = request.player_name
        try:
            board = self._board(request.board)
        except StorageError as error:
            if request.count <= 1:
                raise
            # The ME button waits for ever if it gets less than a page.
            self._failures.log(type(request).__name__, caller, error)
            board = []
        own = next((standing for standing in board if standing.name == name), None)
        if request.count > 1:
            principal = caller.principal if name == caller.name else 0
            seat = Standing(principal, name, len(board) + 1, _zeros(request.board))
            shown = _around(board, own or seat, request)
            total = max(len(board), shown[-1].rank)
        else:
            shown = [own] if own else []
            total = len(board)
        return ReadLeaderboardForPlayerReply(rows=_rows(request.board, shown), board_total=total)

    @handles(ReadLeaderboardByNames)
    def by_names(
        self, request: ReadLeaderboardByNames, caller: Caller
    ) -> ReadLeaderboardByNamesReply:
        """The FRIENDS filter, which names the player too. Who is not on the board gets no row."""
        queries = request.queries
        _refuse_more(len(queries), _MOST_QUERIES)
        _refuse_more(len(request.names), _MOST_NAMES)
        for query in queries:
            _refuse_more(query.part, _HIGHEST_PART)
        if not queries:
            return ReadLeaderboardByNamesReply()
        if len(queries) > 1:
            _log.warning(
                "statistics.more_boards",
                "asks for {count} leaderboards at once and gets only the first",
                who=caller.who,
                count=len(queries),
            )
        names = set(request.names)
        found = [each for each in self._board(queries[0]) if each.name in names]
        friends = [
            Standing(each.principal, each.name, rank, each.values)
            for rank, each in enumerate(found, 1)
        ]
        # Here the game takes it for the last rank that the reply covers, and waits for ever if
        # that is not the end of a page. It counts the rows by itself (mp 01.05 0x2774c8).
        covered = _end_of_page(len(friends), _PAGE) if friends else 0
        return ReadLeaderboardByNamesReply(rows=_rows(queries[0], friends), board_total=covered)

    def _board(self, board: LeaderboardBoard) -> list[Standing]:
        _refuse_more(board.part, _HIGHEST_PART)
        return self._leaderboards.board(board.statistic, board.part)


def _refuse_more(number: int, most: int) -> None:
    if number > most:
        raise CallRefused(ACCESS_DENIED)


def _start_of_page(rank: int, page: int) -> int:
    return (rank - 1) // page * page + 1


def _end_of_page(rank: int, page: int) -> int:
    return _start_of_page(rank, page) + page - 1


def _zeros(board: LeaderboardBoard) -> dict[int, int]:
    return dict.fromkeys(board_columns(board.part), 0)


def _around(
    board: Sequence[Standing], player: Standing, request: ReadLeaderboardForPlayer
) -> list[Standing]:
    """What the ME button needs: the player's row, and all ranks of their page.

    Where the board ends before that, rows of zeros without a name follow. A player who is not on
    the board gets the first of them, with the name: the game looks for it.
    """
    rank = player.rank
    page = request.count - _ADDED_BY_ME
    if page <= 0:
        page = _PAGE
    total = len(board)
    # A page of more than 11 rows can begin further up.
    start = max(min(rank - _ABOVE, _start_of_page(rank, page)), 1)
    end = max(min(start + request.count - 1, total), _end_of_page(rank, page))
    zeros = _zeros(request.board)
    padding = [
        player if at == rank else Standing(0, "", at, zeros)
        for at in range(max(start, total + 1), end + 1)
    ]
    return [*board[start - 1 : end], *padding]


def _rows(board: LeaderboardBoard, standings: Sequence[Standing]) -> list[StatContainer]:
    # The console's clock may be behind ours.
    updated = Moment.from_datetime(datetime.now(UTC) - timedelta(days=1))
    return [
        StatContainer(
            # The game looks up the PSN identity of each that is not 0. Without one, version 1.0
            # draws a line of dashes after the row (docs/leaderboards.md).
            principal=standing.principal,
            player_name=standing.name,
            statistics=[
                StatEntry(
                    statistic=board.statistic,
                    rank=standing.rank,
                    parts=[
                        stat_part(board.statistic, part, value)
                        for part, value in standing.values.items()
                    ],
                    updated=updated,
                )
            ],
        )
        for standing in standings
    ]
