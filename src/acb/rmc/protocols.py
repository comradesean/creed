"""Protocol numbers, from the Go server's protocol.go.

0x7A is left out, as no program has it, and so is 0x32: EBOOT registers it (0x75c730) and
sends nothing on it. "mp" is the 1.0 multiplayer program, EBOOT the single-player one, which
registers many of the mp protocols too. "Inert" means that neither registers it. "Silent"
means registered with no code that sends a request: research/calls-1.00.json has every call.
"""

from enum import IntEnum


class Protocol(IntEnum):
    REMOTE_LOG_DEVICE = 0x01  # mp 0x13f1048; the server calls, not the client
    NAT_TRAVERSAL_RELAY = 0x03  # mp 0x14c478c, 0x14c47cc
    AUTHENTICATION = 0x0A  # TicketGranting; mp 0x14092c0
    SECURE = 0x0B  # mp 0x1409164
    GLOBAL_NOTIFICATION_EVENT = 0x0E  # mp 0x1409fb8; the server calls, not the client
    HEALTH = 0x12  # inert
    MONITORING = 0x13  # inert
    FRIENDS = 0x14  # mp 0x14bb9f0; silent
    MATCH_MAKING = 0x15  # EBOOT 0x75c724; silent
    MESSAGING = 0x17  # inert
    PERSISTENT_STORE = 0x18  # mp 0x13d9fd4
    ACCOUNT_MANAGEMENT = 0x19  # mp 0x1408b00
    MESSAGE_DELIVERY = 0x1B  # inert
    UBI_ACCOUNT_MANAGEMENT = 0x1D  # mp 0x13ebc0c
    NEWS = 0x1F  # mp 0x13e8284
    NEWS_ADMIN = 0x20  # inert
    UBI_NEWS = 0x21  # mp 0x13e6814
    PRIVILEGES = 0x23  # mp 0x14c0574
    TRACKING = 0x24  # mp 0x13e0d24
    LOCALIZATION = 0x27  # mp 0x13e9a84
    LOCALIZATION_ADMIN = 0x28  # inert
    GAME_SESSION = 0x2A  # mp 0x14a3470
    GAME_SESSION_ADMIN = 0x2B  # inert
    SONY_NP = 0x53  # console only; mp 0x1408f14
    SINGLE_PLAYER_STATS = 0x65  # EBOOT 0x3717cc
    HERMES_PLAYER_STATS = 0x6C  # mp 0x14a8d40
    RICH_PRESENCE = 0x6D  # mp 0x14a8cc4; silent
    CLANS = 0x6E  # mp 0x14a8c48; silent
    TRACKING_EXT = 0x6F  # EBOOT 0x45f63c
    META_SESSION = 0x70  # mp 0x14a8bcc
    GAME_INFO = 0x71  # mp 0x14a8b50
    CONTACTS_EXTENSIONS = 0x72  # mp 0x14a8ad4
    AC2_ROME_LEADERBOARD = 0x73  # EBOOT 0x275abc
    HERMES_ACHIEVEMENTS = 0x74  # mp 0x14a8a58; silent
    SOCIAL_NETWORKS = 0x75  # mp 0x14a89c4; silent
    VIRGIN = 0x76  # title update 01.05 only; 0x35b3a0
    UPLAY_WIN = 0x78  # EBOOT 0x45481c
    ACB_PROXY_GAME_PROFILE = 0x79  # EBOOT 0x1d78b4; the Facebook link
