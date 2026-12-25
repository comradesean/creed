"""Protocol 0x73, the challenges of the single-player game, and protocol 0x76, what version 1.05
reports about a match.

No call that reads a board of 0x73 was ever recorded. What the game does with the replies was read
from the program (docs/services.md).
"""

import time
from collections.abc import Mapping, Sequence
from typing import ClassVar

from acb.log import EventLog
from acb.messages.rome_leaderboard import (
    GetFriendScores,
    GetFriendScoresReply,
    GetPlayerRanks,
    GetPlayerRanksReply,
    GetRanks,
    GetRanksCount,
    GetRanksCountReply,
    GetRanksNearPlayer,
    GetRanksNearPlayerReply,
    GetRanksReply,
    LeaderboardEntry,
    StatboardEntry,
    SubmitStats,
    SubmitStatsReply,
)
from acb.messages.virgin import SendInformation, SendInformationReply
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.services.stored_players import (
    LostEvents,
    NoPlaceEvents,
    check_claim,
    is_stored_player,
)
from acb.storage import ChallengeRank, Database, MatchReport, StorageError
from acb.storage.leaderboards import MOST_CHALLENGES

_log = EventLog("statistics")

_MOST = 256  # rows or players, as for the multiplayer leaderboards


class ChallengesService(Service):
    # The game does not look at the reply to `SubmitStats`.
    if_unreadable: ClassVar[Mapping[type[Request], Reply]] = {SubmitStats: SubmitStatsReply()}
    # The boards are not here: an empty one would show the player as first of one, but the game can
    # tell that a call failed.
    if_storage_fails = if_unreadable

    def __init__(self, database: Database) -> None:
        self._players = database.players
        self._leaderboards = database.leaderboards
        self._no_place_events = NoPlaceEvents()
        self._lost_events = LostEvents("SubmitStats")

    def tick(self, now: float) -> None:
        self._no_place_events.tick(now)
        self._lost_events.tick(now)

    def close(self) -> None:
        self._no_place_events.close()
        self._lost_events.close()

    @handles(SubmitStats)
    def store_score(self, request: SubmitStats, caller: Caller) -> SubmitStatsReply:
        mission, score = request.mission_type, request.time_in_milliseconds
        friends = len(request.friend_ids)
        try:
            if not is_stored_player(self._players, caller, "SubmitStats"):
                return SubmitStatsReply()
            if not self._leaderboards.submit(caller.principal, mission, score, friends):
                self._no_place_events.tell("SubmitStats", caller, 1, MOST_CHALLENGES)
            else:
                _log.info(
                    "statistics.challenge_stored",
                    "sent {score} for challenge {mission}, which is stored",
                    who=caller.who,
                    mission=mission,
                    score=score,
                    friends=friends,
                )
        except StorageError as error:
            if self._lost_events.allows(caller, time.monotonic()):
                _log.error(
                    "statistics.challenge_not_stored",
                    "sent {score} for challenge {mission}, which is lost: the "
                    "database cannot be used ({reason})",
                    who=caller.who,
                    mission=mission,
                    score=score,
                    reason=str(error),
                )
            raise
        return SubmitStatsReply()

    @handles(GetFriendScores)
    def friend_scores(self, request: GetFriendScores, caller: Caller) -> GetFriendScoresReply:
        found = self._named(request.mission_type, request.friend_ids)
        return GetFriendScoresReply(entries=[_score(each) for each in found])

    @handles(GetPlayerRanks)
    def player_ranks(self, request: GetPlayerRanks, caller: Caller) -> GetPlayerRanksReply:
        """With the ranks on the whole board."""
        return GetPlayerRanksReply(
            entries=_ranked(self._named(request.mission_type, request.player_ids))
        )

    @handles(GetRanksCount)
    def size(self, request: GetRanksCount, caller: Caller) -> GetRanksCountReply:
        return GetRanksCountReply(count=len(self._leaderboards.challenge(request.mission_type)))

    @handles(GetRanks)
    def page(self, request: GetRanks, caller: Caller) -> GetRanksReply:
        start, size = request.range.offset, request.range.size
        _refuse_more(size)
        board = self._leaderboards.challenge(request.mission_type)
        return GetRanksReply(entries=_ranked(board[start : start + size]))

    @handles(GetRanksNearPlayer)
    def near_player(self, request: GetRanksNearPlayer, caller: Caller) -> GetRanksNearPlayerReply:
        """The top for a player who is not on the board, as an empty screen would tell nothing."""
        count = request.count
        _refuse_more(count)
        board = self._leaderboards.challenge(request.mission_type)
        index = next(
            (at for at, each in enumerate(board) if each.principal == request.player_id), 0
        )
        start = max(min(index - count // 2, len(board) - count), 0)
        return GetRanksNearPlayerReply(entries=_ranked(board[start : start + count]))

    def _named(self, mission: int, principals: Sequence[int]) -> list[ChallengeRank]:
        """Those of the players who are on the board, in its order."""
        _refuse_more(len(principals))
        wanted = set(principals)
        return [each for each in self._leaderboards.challenge(mission) if each.principal in wanted]


class MatchReportsService(Service):
    # The game reads no reply.
    if_unreadable: ClassVar[Mapping[type[Request], Reply]] = {
        SendInformation: SendInformationReply()
    }
    if_storage_fails = if_unreadable

    def __init__(self, database: Database) -> None:
        self._players = database.players
        self._reports = database.match_reports

    @handles(SendInformation)
    def store(self, request: SendInformation, caller: Caller) -> SendInformationReply:
        """The report is the caller's, whatever its `pid` says."""
        if not is_stored_player(self._players, caller, "SendInformation"):
            return SendInformationReply()
        check_claim(request.pid, caller, "SendInformation")
        report = MatchReport(
            session=request.session_id,
            begin=request.begin.packed,
            end=request.end.packed,
            host=request.host,
            has_quit=request.has_quit,
            unique_player_max=request.unique_player_max,
            game_mode=request.game_mode,
            platform=request.platform,
            score=request.score,
            kill_number=request.kill_number,
        )
        self._reports.record(caller.principal, report)
        _log.info(
            "statistics.match_reported",
            "reported match {session} (ended: {ended}, quit: {has_quit}) with score {score} and "
            "{kills} kills",
            who=caller.who,
            session=report.session,
            ended=report.end != 0,
            has_quit=report.has_quit,
            score=report.score,
            kills=report.kill_number,
        )
        return SendInformationReply()


def _refuse_more(number: int) -> None:
    if number > _MOST:
        raise CallRefused(ACCESS_DENIED)


def _score(standing: ChallengeRank) -> StatboardEntry:
    # The game asks for the identity of a principal only when the player opens the card of a row.
    return StatboardEntry(
        player_id=standing.principal, player_name=standing.name, score=standing.score
    )


def _ranked(standings: Sequence[ChallengeRank]) -> list[LeaderboardEntry]:
    return [LeaderboardEntry(rank=each.rank, entry=_score(each)) for each in standings]
