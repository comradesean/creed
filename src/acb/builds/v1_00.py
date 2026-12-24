"""Version 1.0, as on the PlayStation 3 disc (BLUS30537)."""

from acb.builds.base import GameBuild
from acb.messages import (
    account_management,
    authentication,
    contacts,
    game_info,
    game_profile,
    game_session,
    localization,
    meta_session,
    nat_traversal,
    news,
    notification,
    persistent_store,
    player_stats,
    privileges,
    rome_leaderboard,
    secure,
    single_player_stats,
    sony_np,
    tracking,
    tracking_ext,
    ubi_account,
    ubi_news,
    uplay_win,
)
from acb.rmc import CallSet

BUILD = GameBuild(
    name="1.0",
    settings_archive="gamesettings_C50049_D50041_S6155.cxb",  # docs/game-data.md
    session_marker=0,  # docs/matchmaking.md, "Two clients, two ladders"
    # One line for each module of `acb.messages`: `*authentication.CALLS,`
    calls=CallSet(
        *authentication.CALLS,
        *secure.CALLS,
        *persistent_store.CALLS,
        *game_info.CALLS,
        *ubi_account.CALLS,
        *privileges.CALLS,
        *localization.CALLS,
        *tracking_ext.CALLS,
        *game_session.CALLS,
        *nat_traversal.CALLS,
        *contacts.CALLS,
        *sony_np.CALLS,
        *news.CALLS,
        *ubi_news.CALLS,
        *single_player_stats.CALLS,
        *player_stats.CALLS,
        *uplay_win.CALLS,
        *rome_leaderboard.CALLS,
        *game_profile.CALLS,
        *notification.CALLS,
        *account_management.CALLS,
        *tracking.CALLS,
        *meta_session.CALLS,
    ),
    programs={
        "EBOOT.elf": "d26ad03546e70e81793ded4887f95bcb",
        "mp_scimitar_fin.elf": "eef169923c5734543d2efafe15a2084b",
    },
)
