"""The settings file: what it may say, and what a mistake in it gives."""

import logging
import tomllib
from dataclasses import fields, replace
from pathlib import Path

import pytest

from acb.config import Config, ConfigError, load_config
from acb.log import AREAS, OFF, Levels, LogSettings
from acb.services.grade_updates import WeeklyTime
from acb.services.project_legacy import ProjectLegacy

ROOT = Path(__file__).parents[1]
EXAMPLE = ROOT / "acb.example.toml"


def load(folder: Path, text: str) -> Config:
    path = folder / "acb.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def test_the_example_file_equals_the_defaults() -> None:
    defaults = replace(Config(), assets=ROOT / "runtime/assets", runs=ROOT / "runs")
    defaults = replace(defaults, data=ROOT / "data")
    assert load_config(EXAMPLE) == defaults


def test_the_example_file_shows_every_setting() -> None:
    tables = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    shown = [key for table in tables.values() for key in table]
    # `listen` is shown in a comment, because its default follows `address`.
    names = {"cross_mode_matchmaking": "cross_mode"}
    settings = [names.get(key, key) for key in [*shown, "listen"]]
    log = {"console", "file", "keep_runs", "run_megabytes"}
    assert log == {field.name for field in fields(LogSettings)}
    legacy = {field.name for field in fields(ProjectLegacy)}
    others = [name for name in settings if name not in log | legacy]
    assert sorted([*others, "logging", "project_legacy", "named"]) == sorted(
        field.name for field in fields(Config)
    )
    assert tables["logging"].keys() == log
    assert tables["project_legacy"].keys() == legacy


def test_the_example_file_names_every_area() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    comment = text[text.index("An area can differ") : text.index("[logging.console]")]
    assert all(area in comment for area in AREAS)


def test_the_defaults() -> None:
    assert Config() == Config(
        address="127.0.0.1",
        listen="127.0.0.1",
        login_port=21030,
        secure_port=21031,
        http_port=80,
        assets=Path("runtime/assets"),
        runs=Path("runs"),
        data=Path("data"),
        traffic_log=False,
        ticket_trust="log",
        titles=("UP0001-BLUS30537_00",),
        fragment_pace_ms=2,
        templar_update=WeeklyTime(0, 0, 0),
        peer_port_remap=False,
        starting_xp=1000,
        cross_mode=False,
        sign_up_units=10,
        granted_privileges=(),
        sign_in_screen=True,
        credential_edits=False,
        project_legacy=ProjectLegacy(
            save_id=1, cash=0, collections=0, landmarks=0, contracts=0, assassins={}
        ),
        logging=LogSettings(Levels(logging.INFO), Levels(logging.INFO), 30, 100),
    )


def test_without_a_file_the_defaults_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert load_config(None) == Config()
    assert load_config(None).named is None


def test_acb_toml_in_the_current_folder_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "acb.toml").write_text("[game]\nstarting_xp = 5\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert load_config(None).starting_xp == 5
    assert load_config(None).runs == Path("runs")
    assert load_config(None).data == Path("data")


def test_relative_paths_start_at_the_folder_of_the_file(tmp_path: Path) -> None:
    other = (tmp_path / "elsewhere").resolve().as_posix()
    config = load(tmp_path, f"[server]\nassets = 'mine'\nruns = '{other}'\n")
    assert config.assets == tmp_path / "mine"
    assert config.runs == Path(other)
    assert config.data == tmp_path / "data"


def test_every_setting_is_read(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        """
        [server]
        address = "192.0.2.10"
        listen = "192.0.2.11"
        login_port = 1
        secure_port = 2
        http_port = 65535
        assets = "a"
        runs = "r"
        data = "d"
        traffic_log = true
        ticket_trust = "enforce"
        titles = ["XX0000-TEST00000_00", "XX0000-TEST00000_01"]
        fragment_pace_ms = 20
        templar_update = "Sunday 23:05"
        [rpcs3]
        peer_port_remap = true
        [game]
        starting_xp = 0
        cross_mode_matchmaking = true
        sign_up_units = 0
        granted_privileges = [1008, 1]
        [accounts]
        sign_in_screen = false
        [uplay]
        credential_edits = true
        [project_legacy]
        save_id = 18446744073709551615
        cash = 4294967295
        collections = 1
        landmarks = 0x1FFF
        contracts = 0x1FFFFFF
        [project_legacy.assassins]
        0 = 4294967295
        4294967295 = 0
        [logging.console]
        default = "warning"
        matchmaking = "Debug"
        web = "off"
        [logging.file]
        default = "DEBUG"
        player = "ERROR"
        [logging]
        keep_runs = 1
        run_megabytes = 10000
        """,
    )
    assert config == Config(
        address="192.0.2.10",
        listen="192.0.2.11",
        login_port=1,
        secure_port=2,
        http_port=65535,
        assets=tmp_path / "a",
        runs=tmp_path / "r",
        data=tmp_path / "d",
        traffic_log=True,
        ticket_trust="enforce",
        titles=("XX0000-TEST00000_00", "XX0000-TEST00000_01"),
        fragment_pace_ms=20,
        templar_update=WeeklyTime(6, 23, 5),
        peer_port_remap=True,
        starting_xp=0,
        cross_mode=True,
        sign_up_units=0,
        granted_privileges=(1008, 1),
        sign_in_screen=False,
        credential_edits=True,
        project_legacy=ProjectLegacy(
            save_id=2**64 - 1,
            cash=0xFFFF_FFFF,
            collections=1,
            landmarks=0x1FFF,
            contracts=0x01FF_FFFF,
            assassins={0: 0xFFFF_FFFF, 0xFFFF_FFFF: 0},
        ),
        logging=LogSettings(
            console=Levels(logging.WARNING, {"matchmaking": logging.DEBUG, "web": OFF}),
            file=Levels(logging.DEBUG, {"player": logging.ERROR}),
            keep_runs=1,
            run_megabytes=10_000,
        ),
    )


@pytest.mark.parametrize(
    ("address", "listen"), [("127.0.0.2", "127.0.0.1"), ("192.0.2.10", "0.0.0.0")]
)
def test_what_is_listened_on_follows_the_address(tmp_path: Path, address: str, listen: str) -> None:
    assert load(tmp_path, f'[server]\naddress = "{address}"\n').listen == listen
    assert Config(address=address).listen == listen


def test_config_built_in_code_may_use_free_ports() -> None:
    config = Config(login_port=0, secure_port=0, http_port=0)
    assert (config.login_port, config.secure_port, config.http_port) == (0, 0, 0)


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("[servers]\n", "servers"),
        ("speed = 1\n", "speed"),
        ("server = 1\n", "server"),
        ("[server]\nspeed = 1\n", "server.speed"),
        ("[rpcs3]\nspeed = 1\n", "rpcs3.speed"),
        ("[game]\nspeed = 1\n", "game.speed"),
        ("[accounts]\nspeed = 1\n", "accounts.speed"),
        ("[accounts]\nsign_in_screen = 1\n", "accounts.sign_in_screen"),
        ("uplay = 1\n", "uplay"),
        ("[uplay]\nspeed = 1\n", "uplay.speed"),
        ("[uplay]\ncredential_edits = 1\n", "uplay.credential_edits"),
        ("[server]\naddress = 1\n", "server.address"),
        ("[server]\ntraffic_log = 1\n", "server.traffic_log"),
        ("[server]\nlogin_port = '1'\n", "server.login_port"),
        ("[server]\nlogin_port = true\n", "server.login_port"),
        ("[game]\nstarting_xp = true\n", "game.starting_xp"),
        ("[game]\nstarting_xp = -1\n", "game.starting_xp"),
        ("[game]\ncross_mode_matchmaking = 1\n", "game.cross_mode_matchmaking"),
        ("[game]\nstarting_xp = 4294967296\n", "game.starting_xp"),
        ("[game]\nsign_up_units = -1\n", "game.sign_up_units"),
        ("[game]\nsign_up_units = 2147483648\n", "game.sign_up_units"),
        ("[game]\ngranted_privileges = 1\n", "game.granted_privileges"),
        ("[game]\ngranted_privileges = [true]\n", "game.granted_privileges"),
        ("[game]\ngranted_privileges = ['1']\n", "game.granted_privileges"),
        ("[game]\ngranted_privileges = [1, 2]\n", "game.granted_privileges"),
        ("project_legacy = 1\n", "project_legacy"),
        ("[project_legacy]\nspeed = 1\n", "project_legacy.speed"),
        ("[project_legacy]\nsave_id = 0\n", "project_legacy.save_id"),
        ("[project_legacy]\nsave_id = 18446744073709551616\n", "project_legacy.save_id"),
        ("[project_legacy]\ncash = -1\n", "project_legacy.cash"),
        ("[project_legacy]\ncash = 4294967296\n", "project_legacy.cash"),
        ("[project_legacy]\ncollections = true\n", "project_legacy.collections"),
        ("[project_legacy]\ncollections = 4294967296\n", "project_legacy.collections"),
        ("[project_legacy]\nlandmarks = 0x2000\n", "project_legacy.landmarks"),
        ("[project_legacy]\ncontracts = 0x2000000\n", "project_legacy.contracts"),
        ("[project_legacy]\nassassins = 1\n", "project_legacy.assassins"),
        ("[project_legacy.assassins]\nEzio = 1\n", "project_legacy.assassins.Ezio"),
        ("[project_legacy.assassins]\n-1 = 1\n", "project_legacy.assassins.-1"),
        ("[project_legacy.assassins]\n07 = 1\n", "project_legacy.assassins.07"),
        ("[project_legacy.assassins]\n'²' = 1\n", "project_legacy.assassins.²"),
        ("[project_legacy.assassins]\n4294967296 = 1\n", "project_legacy.assassins.4294967296"),
        ("[project_legacy.assassins]\n3 = -1\n", "project_legacy.assassins.3"),
        ("[project_legacy.assassins]\n3 = 4294967296\n", "project_legacy.assassins.3"),
        ("[project_legacy.assassins]\n3 = '5'\n", "project_legacy.assassins.3"),
        ("[project_legacy.assassins]\n3 = true\n", "project_legacy.assassins.3"),
        ("[server]\nlogin_port = 0\n", "server.login_port"),
        ("[server]\nsecure_port = 65536\n", "server.secure_port"),
        ("[server]\nhttp_port = -80\n", "server.http_port"),
        ("[server]\nlogin_port = 21031\n", "server.secure_port"),
        ("[server]\nhttp_port = 21030\n", "server.http_port"),
        ("[server]\naddress = '0.0.0.0'\n", "server.address"),
        ("[server]\naddress = 'localhost'\n", "server.address"),
        ("[server]\nlisten = ''\n", "server.listen"),
        ("[server]\nassets = ''\n", "server.assets"),
        ("[server]\nruns = ''\n", "server.runs"),
        ("logging = 1\n", "logging"),
        ("[logging]\nspeed = 1\n", "logging.speed"),
        ("[logging]\nconsole = 'INFO'\n", "[logging.console]"),
        ("[logging.console]\nspeed = 'INFO'\n", "logging.console.speed"),
        ("[logging.console]\ndefault = 'LOUD'\n", "logging.console.default"),
        ("[logging.console]\ndefault = 'CRITICAL'\n", "logging.console.default"),
        ("[logging.file]\nweb = ''\n", "logging.file.web"),
        ("[logging.file]\ncall = 10\n", "logging.file.call"),
        ("[logging]\nkeep_runs = 0\n", "logging.keep_runs"),
        ("[logging]\nkeep_runs = 10001\n", "logging.keep_runs"),
        ("[logging]\nrun_megabytes = 0\n", "logging.run_megabytes"),
        ("[logging]\nrun_megabytes = 10001\n", "logging.run_megabytes"),
        ("[logging]\nrun_megabytes = true\n", "logging.run_megabytes"),
        ("[server]\nticket_trust = 'yes'\n", "server.ticket_trust"),
        ("[server]\ntitles = []\n", "server.titles"),
        ("[server]\ntitles = 'UP0001-BLUS30537_00'\n", "server.titles"),
        ("[server]\ntitles = [1]\n", "server.titles"),
        ("[server]\ntitles = ['UP0001-BLUS30537_00', '']\n", "server.titles"),
        ("[server]\ntitles = ['BLUS30537']\n", "server.titles"),
        ("[server]\ntitles = ['up0001-blus30537_00']\n", "server.titles"),
        ("[server]\ntitles = ['UP0001-BLUS30537_00 ']\n", "server.titles"),
        ("[server]\nfragment_pace_ms = 0\n", "server.fragment_pace_ms"),
        ("[server]\nfragment_pace_ms = 21\n", "server.fragment_pace_ms"),
        ("[server]\ntemplar_update = 0\n", "server.templar_update"),
        ("[server]\ntemplar_update = ''\n", "server.templar_update must be a day"),
        ("[server]\ntemplar_update = 'monday'\n", 'such as "monday 00:00", not "monday"'),
    ],
)
def test_a_mistake_names_the_setting(tmp_path: Path, text: str, names: str) -> None:
    with pytest.raises(ConfigError) as caught:
        load(tmp_path, text)
    assert names in str(caught.value)
    assert "acb.toml" in str(caught.value)


def test_the_recruits_fit_in_one_reply(tmp_path: Path) -> None:
    def text(count: int) -> str:
        return "[project_legacy.assassins]\n" + "".join(f"{n} = 1\n" for n in range(count))

    assert len(load(tmp_path, text(118)).project_legacy.assassins) == 118
    with pytest.raises(ConfigError, match=r"project_legacy\.assassins .*118.*119"):
        load(tmp_path, text(119))


@pytest.mark.parametrize("value", ["'INFO'", "'LOUD'", "1"])
def test_the_old_log_level_names_the_new_setting(tmp_path: Path, value: str) -> None:
    text = r"acb\.toml: server\.log_level is now default under \[logging\.console\]$"
    with pytest.raises(ConfigError, match=text):
        load(tmp_path, f"[server]\nlog_level = {value}\n")


def test_a_file_that_cannot_be_read_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing.toml"):
        load_config(tmp_path / "missing.toml")
    with pytest.raises(ConfigError, match="line 2"):
        load(tmp_path, "[server]\naddress = ")
