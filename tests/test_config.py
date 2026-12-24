"""The settings file: what it may say, and what a mistake in it gives."""

import tomllib
from dataclasses import fields, replace
from pathlib import Path

import pytest

from acb.config import Config, ConfigError, load_config

ROOT = Path(__file__).parents[1]
EXAMPLE = ROOT / "acb.example.toml"


def load(folder: Path, text: str) -> Config:
    path = folder / "acb.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def test_the_example_file_equals_the_defaults() -> None:
    defaults = replace(Config(), assets=ROOT / "runtime/assets", runs=ROOT / "runs")
    assert load_config(EXAMPLE) == defaults


def test_the_example_file_shows_every_setting() -> None:
    tables = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    shown = [key for table in tables.values() for key in table]
    # `listen` is shown in a comment, because its default follows `address`.
    names = {"cross_mode_matchmaking": "cross_mode"}
    settings = [names.get(key, key) for key in [*shown, "listen"]]
    assert sorted(settings) == sorted(field.name for field in fields(Config))


def test_the_defaults() -> None:
    assert Config() == Config(
        address="127.0.0.1",
        listen="127.0.0.1",
        login_port=21030,
        secure_port=21031,
        http_port=80,
        assets=Path("runtime/assets"),
        log_level="INFO",
        runs=Path("runs"),
        traffic_log=False,
        ticket_trust="off",
        fragment_pace_ms=2,
        peer_port_remap=False,
        starting_xp=1000,
        cross_mode=False,
    )


def test_without_a_file_the_defaults_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert load_config(None) == Config()


def test_acb_toml_in_the_current_folder_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "acb.toml").write_text("[game]\nstarting_xp = 5\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert load_config(None).starting_xp == 5
    assert load_config(None).runs == Path("runs")


def test_relative_paths_start_at_the_folder_of_the_file(tmp_path: Path) -> None:
    other = (tmp_path / "elsewhere").resolve().as_posix()
    config = load(tmp_path, f"[server]\nassets = 'mine'\nruns = '{other}'\n")
    assert config.assets == tmp_path / "mine"
    assert config.runs == Path(other)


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
        log_level = "debug"
        runs = "r"
        traffic_log = true
        ticket_trust = "enforce"
        fragment_pace_ms = 20
        [rpcs3]
        peer_port_remap = true
        [game]
        starting_xp = 0
        cross_mode_matchmaking = true
        """,
    )
    assert config == Config(
        address="192.0.2.10",
        listen="192.0.2.11",
        login_port=1,
        secure_port=2,
        http_port=65535,
        assets=tmp_path / "a",
        log_level="DEBUG",
        runs=tmp_path / "r",
        traffic_log=True,
        ticket_trust="enforce",
        fragment_pace_ms=20,
        peer_port_remap=True,
        starting_xp=0,
        cross_mode=True,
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
        ("[server]\naddress = 1\n", "server.address"),
        ("[server]\ntraffic_log = 1\n", "server.traffic_log"),
        ("[server]\nlogin_port = '1'\n", "server.login_port"),
        ("[server]\nlogin_port = true\n", "server.login_port"),
        ("[game]\nstarting_xp = true\n", "game.starting_xp"),
        ("[game]\nstarting_xp = -1\n", "game.starting_xp"),
        ("[game]\ncross_mode_matchmaking = 1\n", "game.cross_mode_matchmaking"),
        ("[game]\nstarting_xp = 4294967296\n", "game.starting_xp"),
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
        ("[server]\nlog_level = 'LOUD'\n", "server.log_level"),
        ("[server]\nticket_trust = 'yes'\n", "server.ticket_trust"),
        ("[server]\nfragment_pace_ms = 0\n", "server.fragment_pace_ms"),
        ("[server]\nfragment_pace_ms = 21\n", "server.fragment_pace_ms"),
    ],
)
def test_a_mistake_names_the_setting(tmp_path: Path, text: str, names: str) -> None:
    with pytest.raises(ConfigError) as caught:
        load(tmp_path, text)
    assert names in str(caught.value)
    assert "acb.toml" in str(caught.value)


def test_a_file_that_cannot_be_read_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing.toml"):
        load_config(tmp_path / "missing.toml")
    with pytest.raises(ConfigError, match="line 2"):
        load(tmp_path, "[server]\naddress = ")
