"""The server's settings, read from `acb.toml`. `acb.example.toml` describes each one."""

import ipaddress
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from acb.log import AREAS, LEVELS, Levels, LogSettings
from acb.messages.game_profile import ACPLAssassin, GetACPLAssassins, GetACPLAssassinsReply
from acb.messages.privileges import PrivilegeKey
from acb.prudp import FRAGMENT_SIZE
from acb.rmc import ReplyEnvelope
from acb.services.grade_updates import WeeklyTime
from acb.services.project_legacy import ProjectLegacy

_TRUST = ("off", "log", "enforce")
_NEW_WEEK = WeeklyTime(0, 0, 0)  # when the game begins its own
#: Such as "UP0001-BLUS30537_00".
_TITLE = re.compile(r"[A-Z0-9]{6}-[A-Z0-9]{9}_[A-Z0-9]{2}")
_TYPE_NAMES = {str: "text", int: "a whole number", bool: "true or false"}


def _most_recruits() -> int:
    body = GetACPLAssassinsReply(assassins=[]).encode()
    empty = ReplyEnvelope(GetACPLAssassins.protocol, 0, GetACPLAssassins.method, body).encode()
    return (FRAGMENT_SIZE - len(empty)) // len(ACPLAssassin().encode())


#: How many recruits a reply of one packet can hold. Other replies in fragments have hung the game.
MOST_RECRUITS = _most_recruits()


class ConfigError(ValueError):
    """The settings cannot be used; the message says why."""


@dataclass(frozen=True)
class Config:
    """Every setting. The values a file may give are checked here and in `load_config`."""

    #: The address the game is told to use.
    address: str = "127.0.0.1"
    #: The address the server's sockets bind. Left empty, it follows `address`.
    listen: str = ""
    #: A port of 0 takes a free one, which only code can ask for.
    login_port: int = 21030
    secure_port: int = 21031
    http_port: int = 80
    assets: Path = Path("runtime/assets")
    runs: Path = Path("runs")
    #: The folder of the database. `None` keeps all in memory, which only code can ask for.
    data: Path | None = Path("data")
    traffic_log: bool = False
    #: "off", "log" or "enforce": what is done with the PSN ticket that proves who a player is.
    ticket_trust: str = "log"
    #: The service IDs of the game, one of which a PSN ticket must be for.
    titles: tuple[str, ...] = ("UP0001-BLUS30537_00",)
    fragment_pace_ms: int = 2
    #: When the templar grades of the finished week are made, in UTC.
    templar_update: WeeklyTime = _NEW_WEEK
    #: `rpcs3.peer_port_remap` in the file: corrects the addresses that other players are given.
    peer_port_remap: bool = False
    starting_xp: int = 1000
    #: `cross_mode_matchmaking` in the file.
    cross_mode: bool = False
    #: Uplay units that a new Ubisoft account starts with.
    sign_up_units: int = 10
    #: What a player is granted who makes a Ubisoft account: numbers of `PrivilegeKey`.
    granted_privileges: tuple[int, ...] = ()
    #: `accounts.sign_in_screen`: tells a player without a Ubisoft account so.
    sign_in_screen: bool = True
    #: `uplay.credential_edits`: lets the overlay change passwords and e-mail addresses.
    credential_edits: bool = False
    project_legacy: ProjectLegacy = field(default_factory=ProjectLegacy)
    logging: LogSettings = field(default_factory=LogSettings)
    #: No setting: the file that was named. A command in a text needs it to take the same settings.
    named: Path | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        address = _ipv4("server.address", self.address)
        if address.is_unspecified:
            raise ConfigError(f"server.address is what the game connects to; {address} will not do")
        if not self.listen:
            listen = "127.0.0.1" if address.is_loopback else "0.0.0.0"
            object.__setattr__(self, "listen", listen)
        _ipv4("server.listen", self.listen)
        taken: dict[int, str] = {}
        for name in ("login_port", "secure_port", "http_port"):
            port = getattr(self, name)
            _within(f"server.{name}", port, 0, 65535)
            if port in taken:
                raise ConfigError(f"server.{name} and {taken[port]} both use port {port}")
            if port:
                taken[port] = f"server.{name}"
        if self.ticket_trust not in _TRUST:
            raise ConfigError(f"server.ticket_trust must be one of {', '.join(_TRUST)}")
        if not self.titles:
            raise ConfigError(
                "server.titles must hold at least one service ID: with none, no ticket would count"
            )
        for title in self.titles:
            if not _TITLE.fullmatch(title):
                raise ConfigError(
                    f'server.titles holds service IDs such as "UP0001-BLUS30537_00", not "{title}"'
                )
        _within("server.fragment_pace_ms", self.fragment_pace_ms, 1, 20)
        # A statistic is four bytes on the wire.
        _within("game.starting_xp", self.starting_xp, 0, 0xFFFF_FFFF)
        # The Go server kept them in four bytes with a sign.
        _within("game.sign_up_units", self.sign_up_units, 0, 0x7FFF_FFFF)
        if unknown := set(self.granted_privileges) - set(PrivilegeKey):
            known = ", ".join(f"{key:d}" for key in PrivilegeKey)
            raise ConfigError(f"game.granted_privileges can hold {known}, and not {min(unknown)}")
        _check_legacy(self.project_legacy)
        _within("logging.keep_runs", self.logging.keep_runs, 1, 10_000)
        _within("logging.run_megabytes", self.logging.run_megabytes, 1, 10_000)


def _check_legacy(legacy: ProjectLegacy) -> None:
    """The highest are what the replies can hold, or what the game's two tables can."""
    name = "project_legacy"
    # With 0 the game takes the save for unlinked and asks for nothing else.
    _within(f"{name}.save_id", legacy.save_id, 1, 0xFFFF_FFFF_FFFF_FFFF)
    _within(f"{name}.cash", legacy.cash, 0, 0xFFFF_FFFF)
    _within(f"{name}.collections", legacy.collections, 0, 0xFFFF_FFFF)
    _within(f"{name}.landmarks", legacy.landmarks, 0, 0x1FFF)
    _within(f"{name}.contracts", legacy.contracts, 0, 0x01FF_FFFF)
    if (count := len(legacy.assassins)) > MOST_RECRUITS:
        raise ConfigError(f"{name}.assassins can hold {MOST_RECRUITS} recruits, and not {count}")
    for recruit, xp in legacy.assassins.items():
        _within(f"the id in {name}.assassins.{recruit}", recruit, 0, 0xFFFF_FFFF)
        _within(f"{name}.assassins.{recruit}", xp, 0, 0xFFFF_FFFF)


def _ipv4(name: str, value: str) -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(value)
    except ValueError:
        raise ConfigError(
            f'{name} must be an IPv4 address such as "192.168.1.50", not "{value}"'
        ) from None


def _within(name: str, value: int, lowest: int, highest: int) -> None:
    if not lowest <= value <= highest:
        raise ConfigError(f"{name} must be from {lowest} to {highest}, not {value}")


class _Table:
    """One table of the file. Each setting is taken once, so what is left is unknown."""

    def __init__(self, name: str, content: object) -> None:
        if not isinstance(content, dict):
            raise ConfigError(f"{name} must be a table, written as [{name}]")
        self.name = name
        self.left: dict[str, Any] = dict(content)

    def take[T: (str, int, bool)](self, key: str, default: T) -> T:
        value = self.left.pop(key, default)
        # Not isinstance: to Python, `true` is also an int.
        if type(value) is not type(default):
            raise ConfigError(f"{self.name}.{key} must be {_TYPE_NAMES[type(default)]}")
        return value

    def filled(self, key: str, default: str) -> str:
        """Text that may be left out, but not left empty."""
        given = key in self.left
        value = self.take(key, default)
        if given and not value:
            raise ConfigError(f"{self.name}.{key} must not be empty")
        return value

    def port(self, key: str, default: int) -> int:
        value = self.take(key, default)
        _within(f"{self.name}.{key}", value, 1, 65535)
        return value

    def whole_numbers(self, key: str, default: tuple[int, ...]) -> tuple[int, ...]:
        values = self.left.pop(key, list(default))
        if type(values) is not list or any(type(value) is not int for value in values):
            raise ConfigError(f"{self.name}.{key} must be a list of whole numbers, such as [1, 2]")
        return tuple(values)

    def texts(self, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        values = self.left.pop(key, list(default))
        if type(values) is not list or any(type(value) is not str for value in values):
            raise ConfigError(f'{self.name}.{key} must be a list of texts, such as ["a", "b"]')
        return tuple(values)

    def by_number(self) -> dict[int, int]:
        """All that is left of a table of `number = number`."""
        found = {}
        for key in list(self.left):
            # One way to write each, so that none can be there twice.
            if not re.fullmatch(r"0|[1-9][0-9]{0,18}", key):
                raise ConfigError(f"{self.name}.{key}: {key} must be a whole number, such as 7")
            found[int(key)] = self.take(key, 0)
        return found

    def table(self, key: str) -> "_Table":
        return _Table(f"{self.name}.{key}", self.left.pop(key, {}))

    def finish(self) -> None:
        if self.left:
            names = ", ".join(f"{self.name}.{key}" for key in self.left)
            raise ConfigError(f"unknown setting: {names}")


def _read(path: Path) -> dict[str, Any]:
    try:
        # Notepad may put a byte order mark first.
        text = path.read_text(encoding="utf-8-sig")
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        # An error at the very end comes without a line number.
        last = f"at line {text.count(chr(10)) + 1}, the end of the file"
        raise ConfigError(f"{path}: {str(error).replace('at end of document', last)}") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: {error}") from None


def load_config(path: Path | None) -> Config:
    """The settings in `path`, with defaults for what it leaves out.

    `None` reads `acb.toml` in the current folder, and gives the defaults if there is none.
    Relative paths in the file start at its folder.
    """
    named = path
    if path is None:
        path = Path("acb.toml")
        if not path.exists():
            return Config()
    content = _read(path)
    try:
        return replace(_config(content, path.parent), named=named)
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from None


def _levels(table: _Table) -> Levels:
    def level(key: str) -> int:
        name = table.take(key, "").upper()
        if name not in LEVELS:
            raise ConfigError(f"{table.name}.{key} must be one of {', '.join(LEVELS)}")
        return LEVELS[name]

    default = level("default") if "default" in table.left else Levels().default
    levels = Levels(default, {area: level(area) for area in AREAS if area in table.left})
    table.finish()
    return levels


def _log_settings(table: _Table) -> LogSettings:
    usual = LogSettings()
    return LogSettings(
        console=_levels(table.table("console")),
        file=_levels(table.table("file")),
        keep_runs=table.take("keep_runs", usual.keep_runs),
        run_megabytes=table.take("run_megabytes", usual.run_megabytes),
    )


def _weekly_time(table: _Table, key: str, default: WeeklyTime) -> WeeklyTime:
    text = table.take(key, str(default))
    try:
        return WeeklyTime.parse(text)
    except ValueError as error:
        raise ConfigError(f"{table.name}.{key} {error}") from None


def _project_legacy(table: _Table) -> ProjectLegacy:
    usual = ProjectLegacy()
    return ProjectLegacy(
        save_id=table.take("save_id", usual.save_id),
        cash=table.take("cash", usual.cash),
        collections=table.take("collections", usual.collections),
        landmarks=table.take("landmarks", usual.landmarks),
        contracts=table.take("contracts", usual.contracts),
        assassins=table.table("assassins").by_number(),
    )


def _config(content: dict[str, Any], folder: Path) -> Config:
    server = _Table("server", content.pop("server", {}))
    rpcs3 = _Table("rpcs3", content.pop("rpcs3", {}))
    game = _Table("game", content.pop("game", {}))
    accounts = _Table("accounts", content.pop("accounts", {}))
    uplay = _Table("uplay", content.pop("uplay", {}))
    legacy = _Table("project_legacy", content.pop("project_legacy", {}))
    log = _Table("logging", content.pop("logging", {}))
    if content:
        raise ConfigError(f"unknown setting: {', '.join(content)}")
    if "log_level" in server.left:
        raise ConfigError("server.log_level is now default under [logging.console]")
    usual = Config()
    config = Config(
        address=server.take("address", usual.address),
        listen=server.filled("listen", ""),
        login_port=server.port("login_port", usual.login_port),
        secure_port=server.port("secure_port", usual.secure_port),
        http_port=server.port("http_port", usual.http_port),
        assets=folder / server.filled("assets", str(usual.assets)),
        runs=folder / server.filled("runs", str(usual.runs)),
        data=folder / server.filled("data", str(usual.data)),
        traffic_log=server.take("traffic_log", usual.traffic_log),
        ticket_trust=server.take("ticket_trust", usual.ticket_trust),
        titles=server.texts("titles", usual.titles),
        fragment_pace_ms=server.take("fragment_pace_ms", usual.fragment_pace_ms),
        templar_update=_weekly_time(server, "templar_update", usual.templar_update),
        peer_port_remap=rpcs3.take("peer_port_remap", usual.peer_port_remap),
        starting_xp=game.take("starting_xp", usual.starting_xp),
        cross_mode=game.take("cross_mode_matchmaking", usual.cross_mode),
        sign_up_units=game.take("sign_up_units", usual.sign_up_units),
        granted_privileges=game.whole_numbers("granted_privileges", usual.granted_privileges),
        sign_in_screen=accounts.take("sign_in_screen", usual.sign_in_screen),
        credential_edits=uplay.take("credential_edits", usual.credential_edits),
        project_legacy=_project_legacy(legacy),
        logging=_log_settings(log),
    )
    for table in (server, rpcs3, game, accounts, uplay, legacy, log):
        table.finish()
    return config
