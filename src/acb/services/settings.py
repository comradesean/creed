"""Protocols 0x71 and 0x18: the settings archive, first its size and then its contents.

The name of the archive is what tells the versions of the game apart.
"""

from collections.abc import Mapping

from acb.builds.all import build_for_archive
from acb.log import EventLog
from acb.messages.game_info import (
    GameFile,
    GetFileListOnGameStorage,
    GetFileListOnGameStorageReply,
)
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.services.last_builds import LastBuilds

_log = EventLog("player")

_MOST_LOGGED = 100  # characters of a file name, which a client can make as long as it likes


class SettingsService(Service):
    """`last_builds` is the one that the `SecureService` has, too."""

    def __init__(self, archives: Mapping[str, bytes], last_builds: LastBuilds) -> None:
        self._archives = {name.lower(): contents for name, contents in archives.items()}
        self._last_builds = last_builds

    @handles(GetFileListOnGameStorage)
    def file_list(
        self, request: GetFileListOnGameStorage, caller: Caller
    ) -> GetFileListOnGameStorageReply:
        """An unknown file is listed with the size it will be served with, which is 0."""
        contents = self._find(request.name, caller) or b""
        files = [GameFile(name=request.name, size=len(contents))]
        return GetFileListOnGameStorageReply(files=files[: request.max_elements or None])

    @handles(GetItem)
    def item(self, request: GetItem, caller: Caller) -> GetItemReply:
        """An unknown version is refused and not given another version's archive, which would
        hide that it is unknown."""
        contents = self._find(request.name, caller)
        if contents is None and _is_settings_archive(request.name):
            raise CallRefused(ACCESS_DENIED)
        if contents is not None:
            build = caller.session.build
            _log.debug(
                "settings.downloaded",
                "downloads the settings archive of build {build}",
                who=caller.who,
                build=build.name if build else None,
            )
        return GetItemReply(contents=contents or b"", success=True)

    def _find(self, name: str, caller: Caller) -> bytes | None:
        """The archive of this name, if it is one. It also says which version the caller is."""
        if not _is_settings_archive(name):
            _log.warning(
                "settings.file_unknown",
                "asks for the unknown file {file!r}, a name of {length} characters",
                who=caller.who,
                file=name[:_MOST_LOGGED],
                length=len(name),
            )
            return None
        build = caller.session.build = build_for_archive(name)
        if build is not None and caller.player is not None:
            self._last_builds.remember(caller.player.principal, build)
        contents = self._archives.get(name.lower())
        if contents is None:
            _log.error(
                "settings.archive_missing",
                "asks for the settings archive {file!r}, a name of {length} characters, which is "
                "not here",
                who=caller.who,
                file=name[:_MOST_LOGGED],
                length=len(name),
            )
        return contents


def _is_settings_archive(name: str) -> bool:
    lower = name.lower()
    return lower.startswith("gamesettings_") and lower.endswith(".cxb")
