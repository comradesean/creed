"""What a start needs from the settings: the files that are read and the ports that are opened.

Each raises `StartError` for what would stop the server. The command `check` tries them too.
"""

import errno
import os
from collections.abc import Callable, Mapping
from pathlib import Path

from acb.builds import GameBuild
from acb.builds.all import ALL_BUILDS
from acb.capture import TrafficLog
from acb.config import Config
from acb.formats.catalog import Catalog, load_catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import BadTicket, TicketChecker, Trust
from acb.formats.settings_archive import build_settings_archive
from acb.prudp import Address, UdpPort
from acb.services.account import privacy_statement
from acb.storage import StorageError, try_database
from acb.web import ContentFolder, Count, HttpListener, OverlayEvents, Route, pictures


class StartError(Exception):
    """The server cannot start; the message says why, in one line."""


def settings_archives(config: Config) -> dict[str, bytes]:
    """The settings archives, by the name the game asks for.

    A build without its folder has none. That is an error only if no build has one.
    """
    archives = {}
    for build in ALL_BUILDS:
        folder = _settings_folder(config, build)
        try:
            if _is_there(folder):
                archives[build.settings_archive] = build_settings_archive(folder)
        except (OSError, ValueError) as error:
            raise StartError(
                f"server.assets: no settings archive from {folder}: {reason_of(error)}"
            ) from error
    if not archives:
        folders = " and no ".join(str(_settings_folder(config, build)) for build in ALL_BUILDS)
        raise StartError(f"server.assets: no settings archive: there is no {folders}")
    return archives


def missing_settings(config: Config, archives: Mapping[str, bytes]) -> dict[str, Path]:
    """The folders that `settings_archives` did not find, by the name of the build."""
    return {
        build.name: _settings_folder(config, build)
        for build in ALL_BUILDS
        if build.settings_archive not in archives
    }


def _settings_folder(config: Config, build: GameBuild) -> Path:
    return config.assets / "gamesettings" / Path(build.settings_archive).stem


def _is_there(path: Path) -> bool:
    """Raises if it cannot be told, where newer versions of `Path.exists` say no."""
    try:
        path.stat()
    except FileNotFoundError:
        return False
    return True


def privacy_text(config: Config) -> str:
    """The privacy statement. Without the file there is none, which is no error."""
    path = config.assets / "privacy.txt"
    try:
        text = path.read_text(encoding="utf-8-sig")
        privacy_statement(text)  # refuses one that does not fit
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {reason_of(error)}") from error
    return text


def catalog_file(config: Config) -> Path:
    return config.assets / "uplay" / "catalog.json"


def uplay_catalog(config: Config) -> Catalog | None:
    """The Uplay rewards and actions. `None` without the file, which is no error."""
    path = catalog_file(config)
    try:
        return load_catalog(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {reason_of(error)}") from error


def content_folder(config: Config) -> Path | None:
    """Where the files lie that the Uplay overlay downloads. `None` if all is kept in memory."""
    return None if config.data is None else config.data / "content"


def missing_content(config: Config, catalog: Catalog) -> list[Path]:
    """The files that the Uplay overlay needs and that are not there, which is no error."""
    folder = content_folder(config)
    if folder is None:
        return []
    content = ContentFolder(folder, OverlayEvents())  # which answers nobody, so it logs nothing
    return [folder / name for name in content.missing(pictures(catalog))]


def news_file(config: Config) -> tuple[NewsFile, list[str]]:
    """The news of the menu, and what the owner should know about its file.

    The file may come later, and an item that cannot be shown is left out. Neither is an error.
    """
    path = config.assets / "news.json"
    news = NewsFile(path)
    try:
        return news, [f"{path}: {problem}" for problem in news.check()]
    except FileNotFoundError:
        return news, [f"there is no {path}, so the menu shows no news"]
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {reason_of(error)}") from error


def psn_keys_folder(config: Config) -> Path | None:
    """Where the keys of Sony lie that `ticket_checker` reads."""
    return None if config.data is None else config.data / "psn_keys"


def ticket_checker(config: Config) -> TicketChecker:
    rpcn_key = config.assets / "ticket_public.pem"
    try:
        return TicketChecker(
            Trust(config.ticket_trust), rpcn_key, psn_keys_folder(config), config.titles
        )
    except BadTicket as error:
        raise StartError(f"server.ticket_trust: {error}") from error


def try_runs(config: Config) -> None:
    """Whether a run could have its folder. For `check`, so it leaves nothing behind."""
    if problem := _folder_problem(config.runs):
        raise runs_error(config, problem)


def try_data(config: Config) -> None:
    """Whether the database could be opened or made. For `check`, so it leaves nothing behind."""
    file = database_file(config)
    if file is None:
        return
    # SQLite needs files beside the database, so the folder matters also if that is there.
    if problem := _folder_problem(file.parent):
        raise StartError(f"server.data: no database in {file.parent}: {problem}")
    try:
        try_database(file)
    except StorageError as error:
        raise StartError(f"server.data: {error}") from error


def _folder_problem(wanted: Path) -> str:
    """Why nothing can be put in this folder, which need not be there yet, or nothing."""
    places = (wanted, *wanted.parents)
    try:
        folder = next((path for path in places if path.exists()), None)
        if folder is None:  # such as a drive that is not there
            return f"{places[-1]} does not exist"
        if not folder.is_dir():
            return f"{folder} is not a folder"
        trial = folder / f".acb-check-{os.getpid()}"
        trial.mkdir()
        trial.rmdir()
    except OSError as error:
        return reason_of(error)
    return ""


def database_file(config: Config) -> Path | None:
    """`None` if the server keeps everything in memory."""
    return None if config.data is None else config.data / "acb.sqlite"


def runs_error(config: Config, reason: str) -> StartError:
    return StartError(f"server.runs: no logs in {config.runs}: {reason}")


def open_traffic_log(path: Path) -> TrafficLog:
    try:
        return TrafficLog(path)
    except OSError as error:
        raise StartError(f"server.traffic_log: {path}: {reason_of(error)}") from error


def open_udp(
    config: Config, setting: str, tap: Callable[[bool, Address, bytes], None] | None = None
) -> UdpPort:
    """The port that `setting` names, `login_port` or `secure_port`."""
    port = getattr(config, setting)
    try:
        return UdpPort(config.listen, port, pace=config.fragment_pace_ms / 1000, tap=tap)
    except OSError as error:
        raise _port_error(config, setting, error) from error


def open_http(
    config: Config, routes: Mapping[str, Route], count: Count | None = None
) -> HttpListener:
    try:
        return HttpListener(config.listen, config.http_port, routes, count)
    except OSError as error:
        raise _port_error(config, "http_port", error) from error


def _port_error(config: Config, setting: str, error: OSError) -> StartError:
    where = f"{config.listen} port {getattr(config, setting)}"
    name = "server.listen" if error.errno == errno.EADDRNOTAVAIL else f"server.{setting}"
    return StartError(f"{name}: cannot listen on {where}: {reason_of(error)}")


def reason_of(error: Exception) -> str:
    """Without the error number and the path that `str` adds to an `OSError`."""
    return (isinstance(error, OSError) and error.strerror) or str(error)
