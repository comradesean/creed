"""What backs the calls of a version: our captures, the server's logs and research's list.

This is about our research and not about the game, so a `GameBuild` does not hold it. A build
made from another one would otherwise claim evidence that nobody has.
"""

from dataclasses import dataclass

from acb.messages import (
    authentication,
    contacts,
    game_info,
    game_profile,
    game_session,
    localization,
    nat_traversal,
    news,
    persistent_store,
    player_stats,
    privileges,
    rome_leaderboard,
    secure,
    single_player_stats,
    sony_np,
    tracking_ext,
    ubi_account,
    ubi_news,
    uplay_win,
)
from acb.rmc import Request


@dataclass(frozen=True)
class Evidence:
    captured: frozenset[type[Request]]  # calls whose request is in our captures
    logged: frozenset[type[Request]]  # in no capture, but a server log holds a whole request
    call_list: str  # research's list of every call the programs can make, from the root


V1_00 = Evidence(
    captured=frozenset(
        {
            authentication.Login,
            authentication.RequestTicket,
            secure.RegisterEx,
            persistent_store.GetItem,
            ubi_account.GetAccount,
            privileges.GetPrivileges,
            localization.SetLocaleCode,
            tracking_ext.GetTagConfiguration,
            game_info.GetFileListOnGameStorage,
            nat_traversal.RequestProbeInitiation,
            nat_traversal.InitiateProbe,
            game_session.CreateSession,
            game_session.UpdateSession,
            game_session.MigrateSession,
            game_session.LeaveSession,
            game_session.SearchSessions,
            game_session.AddParticipants,
            game_session.RemoveParticipants,
            game_session.RegisterUrls,
            game_session.AbandonSession,
            contacts.RetrieveGameSessionFromContact,
            sony_np.LookupSceNpIds,
            news.GetChannelsByTypes,
            news.GetNewsHeaders,
            news.GetNewsMessages,
            news.GetNumberOfNews,
            ubi_news.GetNewsChannel,
            single_player_stats.WritePlayerStats,
            player_stats.SendPlayerStats,
            player_stats.ReadPlayerStats,
            player_stats.ReadLeaderboardByRange,
            player_stats.ReadLeaderboardForPlayer,
            uplay_win.GetRewards,
        }
    ),
    logged=frozenset(
        {
            ubi_account.CreateAccount,
            ubi_account.LinkAccount,
            ubi_account.GetTOS,
            ubi_account.ValidateUsername,
            player_stats.ReadLeaderboardByNames,
            rome_leaderboard.SubmitStats,
            uplay_win.GetActions,
            uplay_win.SetActionCompleted,
            uplay_win.SetActionsCompleted,
            uplay_win.GetUserToken,
            game_profile.RegisterSaveGame,
        }
    ),
    call_list="research/calls-1.00.json",
)
