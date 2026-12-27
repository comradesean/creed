"""One class per protocol, or per group of small ones, which turns messages into replies, and
the dispatcher in front of them.

All of it but the work of a `Later` runs on the one thread that calls `Dispatcher.answer`.
"""

from collections.abc import Callable, Mapping, Sequence

from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import TicketChecker
from acb.game import Matchmaking, OverlayTokens
from acb.services.account import AccountService, NewAccounts
from acb.services.authentication import AuthenticationService, SecureServer
from acb.services.caller import Caller, Session
from acb.services.challenges import ChallengesService, MatchReportsService
from acb.services.contacts import ContactsService
from acb.services.dispatcher import CallRefused, Dispatcher, Outcome, Service, handles
from acb.services.game_session import GameSessionService
from acb.services.grade_updates import GradeUpdates
from acb.services.last_builds import LastBuilds
from acb.services.later import Later, WorkThread
from acb.services.leaderboards import LeaderboardsService
from acb.services.lobby import LobbyService
from acb.services.nat_traversal import NatTraversalService
from acb.services.news import NewsService
from acb.services.players import PlayersService
from acb.services.project_legacy import ProjectLegacy, ProjectLegacyService
from acb.services.rewards import RewardsService
from acb.services.secure import SecureService, port_correction
from acb.services.settings import SettingsService
from acb.services.storage_failures import StorageFailures
from acb.storage import Database

__all__ = [
    "CallRefused",
    "Caller",
    "Dispatcher",
    "GradeUpdates",
    "Later",
    "Outcome",
    "SecureServer",
    "Service",
    "Session",
    "StorageFailures",
    "WorkThread",
    "game_services",
    "handles",
]


def game_services(
    *,
    database: Database,
    matchmaking: Matchmaking,
    overlay_tokens: OverlayTokens,
    secure_server: SecureServer,
    issue_ticket: Callable[[int, str, int, str], bytes],
    checker: TicketChecker,
    archives: Mapping[str, bytes],
    privacy: str,
    starting_xp: int,
    remap_peer_port: bool,
    sign_in_screen: bool,
    catalog: Catalog,
    sign_up_units: int,
    granted_privileges: Sequence[int],
    news: NewsFile,
    project_legacy: ProjectLegacy,
    failures: StorageFailures,
) -> list[Service]:
    """The services from the sign-in to the match.

    `issue_ticket` takes a principal, its name, the principal the ticket is for and the IP address
    that asks. `archives` holds the settings archives by name, and `privacy` the text of the
    statement, or nothing.

    `remap_peer_port` corrects the port that RPCS3 gets wrong in the addresses that other players
    are given. The reply to a registration has the port that we saw.

    `sign_in_screen` tells a player without a Ubisoft account so. `sign_up_units` are Uplay units
    for a new account, and `granted_privileges` are for the player who made it.

    `failures` is the one that the `Dispatcher` has, too.
    """
    new_accounts = NewAccounts()
    last_builds = LastBuilds()
    correct_port = port_correction(remap_peer_port)
    return [
        AuthenticationService(database.players, secure_server, issue_ticket, starting_xp, failures),
        SecureService(checker, database.players, matchmaking, correct_port, failures, last_builds),
        SettingsService(archives, last_builds),
        AccountService(
            database,
            privacy,
            new_accounts,
            failures,
            sign_in_screen=sign_in_screen,
            sign_up_units=sign_up_units,
            granted_privileges=granted_privileges,
        ),
        RewardsService(database, catalog, new_accounts, overlay_tokens, failures),
        NewsService(news),
        ProjectLegacyService(project_legacy),
        PlayersService(database),
        LeaderboardsService(database.leaderboards, failures),
        ChallengesService(database),
        MatchReportsService(database),
        LobbyService(database.players),
        GameSessionService(matchmaking, correct_port),
        NatTraversalService(matchmaking.players),
        ContactsService(matchmaking, database.players),
    ]
