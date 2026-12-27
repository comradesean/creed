"""`check` says what would stop `serve`, and what the owner should know."""

import os
import socket
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from psn_tickets import psn_key, write_keys

from acb.__main__ import main
from acb.builds.all import ALL_BUILDS
from acb.check import check
from acb.config import Config
from acb.formats.catalog import load_catalog
from acb.prudp import UdpPort
from acb.sim.invented import make_settings
from acb.storage import Database

ASSETS = Path(__file__).parents[1] / "runtime" / "assets"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """The files in git are enough for a server."""
    runs = tmp_path / "runs"
    data = tmp_path / "data"
    return Config(login_port=0, secure_port=0, http_port=0, assets=ASSETS, runs=runs, data=data)


def errors(config: Config) -> list[str]:
    lines = check(config)
    assert all(line.startswith(("error: ", "note: ")) and "\n" not in line for line in lines)
    return [line for line in lines if line.startswith("error: ")]


def trust_notes(config: Config) -> list[str]:
    return [line for line in check(config) if line.startswith("note: server.ticket_trust")]


@pytest.mark.parametrize("trust", ["off", "log"])
def test_without_enforcing_anyone_can_log_in(config: Config, trust: str) -> None:
    [note] = trust_notes(replace(config, ticket_trust=trust))
    assert note.startswith(f'note: server.ticket_trust is "{trust}"')
    assert "anyone can log in under any name" in note


@pytest.mark.parametrize("trust", ["log", "enforce"])
def test_the_titles_are_told_where_they_count(config: Config, trust: str) -> None:
    titles = ("XX0000-TEST00000_00", "XX0000-TEST00000_01")
    [note] = trust_notes(replace(config, ticket_trust=trust, titles=titles))
    assert "server.titles" in note
    assert "XX0000-TEST00000_00, XX0000-TEST00000_01" in note
    [note] = trust_notes(replace(config, ticket_trust=trust))
    assert "UP0001-BLUS30537_00" in note


@pytest.mark.parametrize("trust", ["off", "log", "enforce"])
@pytest.mark.parametrize("allowed", [False, True])
def test_credential_edits_without_enforcing_are_told(
    config: Config, trust: str, allowed: bool
) -> None:
    lines = check(replace(config, ticket_trust=trust, credential_edits=allowed))
    found = [line for line in lines if line.startswith("note: uplay.credential_edits")]
    assert len(found) == (1 if allowed and trust != "enforce" else 0)


def test_enforcing_names_the_issuers_that_have_a_key(config: Config) -> None:
    strict = replace(config, ticket_trust="enforce")
    [note] = trust_notes(strict)
    assert note.startswith('note: server.ticket_trust is "enforce"')
    assert "issued by RPCN." in note
    assert "All others are refused" in note
    assert config.data
    write_keys(config.data / "psn_keys", "90a1b2c3", psn_key())
    [note] = trust_notes(strict)
    assert "issued by RPCN, 90a1b2c3." in note
    (config.data / "psn_keys" / "90a1b2c3.pem").write_bytes(b"hello")
    [line] = errors(strict)
    assert "server.ticket_trust" in line
    assert "90a1b2c3.pem" in line


@pytest.mark.parametrize("trust", ["log", "enforce"])
def test_a_key_that_is_needed_and_missing(config: Config, tmp_path: Path, trust: str) -> None:
    found = errors(replace(config, assets=tmp_path, ticket_trust=trust))
    [line] = [line for line in found if "server.ticket_trust" in line]
    assert "ticket_public.pem" in line


TREES = {"1.0": "gamesettings_C50049_D50041_S6155", "1.05": "gamesettings_C60257_D50041_S6155"}


def make_tree(assets: Path, build: str) -> Path:
    make_settings(assets, [each for each in ALL_BUILDS if each.name == build])
    return assets / "gamesettings" / TREES[build]


def test_without_any_settings_tree(config: Config, tmp_path: Path) -> None:
    lines = check(replace(config, assets=tmp_path, ticket_trust="off"))
    [line] = [line for line in lines if "gamesettings" in line]
    assert line.startswith("error: server.assets")
    assert all(tree in line for tree in TREES.values())


@pytest.mark.parametrize(("there", "missing"), [("1.0", "1.05"), ("1.05", "1.0")])
def test_the_missing_settings_tree_of_one_version_is_only_a_note(
    config: Config, tmp_path: Path, there: str, missing: str
) -> None:
    make_tree(tmp_path, there)
    changed = replace(config, assets=tmp_path, ticket_trust="off")
    assert errors(changed) == []
    [line] = [line for line in check(changed) if "gamesettings" in line]
    assert line.startswith("note: ")
    assert str(tmp_path / "gamesettings" / TREES[missing]) in line
    assert f"version {missing} " in line
    assert not [line for line in check(config) if "gamesettings" in line]


def test_a_settings_tree_that_cannot_be_used_is_an_error(config: Config, tmp_path: Path) -> None:
    make_tree(tmp_path, "1.0")
    (make_tree(tmp_path, "1.05") / "globalparams.xml").unlink()
    [line] = errors(replace(config, assets=tmp_path, ticket_trust="off"))
    assert "server.assets" in line
    assert TREES["1.05"] in line
    assert TREES["1.0"] not in line


def test_a_settings_tree_that_cannot_be_looked_at_is_not_missing(
    config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_tree(tmp_path, "1.0")
    closed = make_tree(tmp_path, "1.05")
    stat = Path.stat

    def refuse(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == closed:
            raise PermissionError(13, "denied")
        return stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", refuse)
    [line] = errors(replace(config, assets=tmp_path, ticket_trust="off"))
    assert TREES["1.05"] in line
    assert "denied" in line


def test_a_privacy_text_that_does_not_fit(config: Config, tmp_path: Path) -> None:
    (tmp_path / "privacy.txt").write_text("x" * 65535, encoding="utf-8")
    [_, line] = errors(replace(config, assets=tmp_path, ticket_trust="off"))
    assert "server.assets" in line
    assert "privacy.txt" in line


def test_a_damaged_catalog(config: Config, tmp_path: Path) -> None:
    (tmp_path / "uplay").mkdir()
    (tmp_path / "uplay" / "catalog.json").write_text('{"rewards": []}', encoding="utf-8")
    [_, line] = errors(replace(config, assets=tmp_path, ticket_trust="off"))
    assert "server.assets" in line
    assert "catalog.json" in line
    assert "actions" in line


def test_a_missing_catalog_is_only_a_note(config: Config, tmp_path: Path) -> None:
    lines = check(replace(config, assets=tmp_path))
    [note] = [line for line in lines if "catalog.json" in line]
    assert note.startswith("note: ")
    assert not [line for line in check(config) if "catalog.json" in line]


def test_check_names_what_is_missing(config: Config) -> None:
    def notes() -> list[str]:
        return [line for line in check(config) if "overlay" in line]

    assert config.data
    content = config.data / "content"
    [note] = notes()
    assert note.startswith("note: ")
    # Four files, two pictures of the game, and those of 7 rewards and 4 actions.
    assert " 17 " in note
    assert str(content / "Packages/1.0.1/Main.pkg") in note
    assert "-m acb overlay build" in note
    assert "--config" not in note
    named = check(replace(config, named=Path("other.toml")))
    assert [line for line in named if line.endswith("-m acb overlay build --config other.toml")]
    assert errors(config) == []

    catalog = load_catalog(ASSETS / "uplay" / "catalog.json")
    names = [
        "Packages/1.0.1/Main.pkg",
        "Packages/1.0.1/Main.pkz.cpf",
        "UPlay10/Localized/en-us.xml",
        "Games/Common/iconList.xml",
        "Games/ACB/caroussel/UplayPanel.jpg",
        "Games/ACB/gameImg/logo.jpg",
        *(each.image for each in (*catalog.rewards, *catalog.actions)),
    ]
    for name in names:
        (content / name).parent.mkdir(parents=True, exist_ok=True)
        (content / name).write_bytes(b"invented")
    assert notes() == []
    (content / names[-1]).unlink()
    [note] = notes()
    assert " 1 " in note
    assert str(content / names[-1]) in note


def test_the_files_of_the_overlay_are_looked_for_without_a_good_catalog(
    config: Config, tmp_path: Path
) -> None:
    (tmp_path / "uplay").mkdir()
    (tmp_path / "uplay" / "catalog.json").write_text("{", encoding="utf-8")
    lines = check(replace(config, assets=tmp_path))
    assert len([line for line in lines if "catalog.json" in line]) == 1
    assert [line for line in lines if "overlay build" in line and " 6 " in line]


def test_a_damaged_news_file(config: Config, tmp_path: Path) -> None:
    (tmp_path / "news.json").write_text('{"version": 2, "items": []}', encoding="utf-8")
    [_, line] = errors(replace(config, assets=tmp_path, ticket_trust="off"))
    assert "server.assets" in line
    assert "news.json" in line
    assert "version" in line


def test_a_missing_news_file_and_a_bad_item_are_only_notes(config: Config, tmp_path: Path) -> None:
    def note() -> str:
        [line] = [each for each in check(replace(config, assets=tmp_path)) if "news.json" in each]
        assert line.startswith("note: ")
        return line

    assert "there is no" in note()
    text = '{"version": 1, "items": [{"title": "Good"}, {"body": "text"}]}'
    (tmp_path / "news.json").write_text(text, encoding="utf-8")
    assert "item 2" in note()
    assert "title" in note()


def test_runs_that_is_a_file(config: Config) -> None:
    config.runs.write_text("", encoding="utf-8")
    for runs in (config.runs, config.runs / "deeper"):
        [line] = errors(replace(config, runs=runs))
        assert "server.runs" in line
        assert str(config.runs) in line


def test_runs_that_is_not_writable(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "mkdir", refuse)
    [line, data] = errors(config)
    assert "server.runs" in line
    assert "server.data" in data
    assert "denied" in line


def test_runs_on_a_drive_that_is_not_there(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "exists", lambda self: False)
    [line, data] = errors(config)
    assert "server.runs" in line
    assert "server.data" in data
    assert "does not exist" in line


def test_runs_that_cannot_be_looked_at(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Path) -> bool:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "exists", refuse)
    [line, data] = errors(config)
    assert "server.runs" in line
    assert "server.data" in data
    assert "denied" in line


def test_data_that_is_a_file(config: Config, tmp_path: Path) -> None:
    (tmp_path / "data").write_text("", encoding="utf-8")
    for data in (tmp_path / "data", tmp_path / "data" / "deeper"):
        [line] = errors(replace(config, data=data))
        assert "server.data" in line
        assert str(tmp_path / "data") in line


def test_a_database_that_cannot_be_used(config: Config) -> None:
    assert config.data
    config.data.mkdir()
    file = config.data / "acb.sqlite"
    file.write_bytes(b"not a database, " * 100)
    [line] = errors(config)
    assert "server.data" in line
    assert str(file) in line
    assert file.read_bytes() == b"not a database, " * 100


def test_check_creates_no_database(config: Config, tmp_path: Path) -> None:
    assert config.data
    assert errors(config) == []
    assert list(tmp_path.iterdir()) == []
    with closing(Database(config.data / "acb.sqlite")) as database:
        database.players.principal_for("testplayer1")
    before = (config.data / "acb.sqlite").read_bytes()
    assert errors(config) == []
    assert [path.name for path in config.data.iterdir()] == ["acb.sqlite"]
    assert (config.data / "acb.sqlite").read_bytes() == before


def test_without_a_data_folder_there_is_nothing_to_try(config: Config) -> None:
    assert errors(replace(config, data=None)) == []


def test_nothing_is_left_in_or_for_runs(config: Config) -> None:
    folder = config.runs.parent
    assert errors(config) == []
    assert list(folder.iterdir()) == []
    config.runs.mkdir()
    assert errors(config) == []
    assert list(folder.rglob("*")) == [config.runs]


@pytest.mark.parametrize("taken_by", ["127.0.0.1", "::"])
def test_every_port_in_use_is_reported(
    config: Config, hold_port: Callable[..., socket.socket], taken_by: str
) -> None:
    before = set(threading.enumerate())
    with (
        hold_port(socket.SOCK_DGRAM, taken_by) as login,
        hold_port(socket.SOCK_DGRAM, taken_by) as secure,
        hold_port(socket.SOCK_STREAM, taken_by) as web,
    ):
        taken = replace(
            config,
            login_port=login.getsockname()[1],
            secure_port=secure.getsockname()[1],
            http_port=web.getsockname()[1],
        )
        found = errors(taken)
        assert len(found) == 3
        for setting, line in zip(("login_port", "secure_port", "http_port"), found, strict=True):
            assert f"server.{setting}" in line
            assert str(getattr(taken, setting)) in line
    # The same ports, now free: it does not report its own, nor keeps one.
    assert errors(taken) == []
    assert errors(taken) == []
    assert set(threading.enumerate()) == before


def write(folder: Path, text: str) -> list[str]:
    path = folder / "acb.toml"
    path.write_text(text, encoding="utf-8")
    return ["check", "--config", str(path)]


def test_the_command_fails_only_for_what_stops_the_server(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        closing(UdpPort("127.0.0.1", 0)) as one,
        closing(UdpPort("127.0.0.1", 0)) as two,
        socket.create_server(("127.0.0.1", 0)) as web,
    ):
        ports = (one.number, two.number, web.getsockname()[1])
    login, secure, http = ports
    text = (
        f"[server]\nlogin_port = {login}\nsecure_port = {secure}\nhttp_port = {http}\n"
        f"assets = '{ASSETS}'\n"
    )
    main(write(tmp_path, text))
    assert capsys.readouterr().out.startswith("note: ")
    assert not (tmp_path / "runs").exists()
    assert not (tmp_path / "data").exists()
    with pytest.raises(SystemExit) as caught:
        main(write(tmp_path, text.replace(str(ASSETS), "nothing")))
    assert caught.value.code == 1
    assert "error: server.assets" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["check", "serve"])
def test_a_wrong_time_for_the_templar_grades(tmp_path: Path, command: str) -> None:
    arguments = write(tmp_path, "[server]\ntemplar_update = 'monday 24:00'\n")
    with pytest.raises(SystemExit, match=r'error: .*server\.templar_update .*"monday 00:00"'):
        main([command, *arguments[1:]])


@pytest.mark.parametrize("command", ["check", "serve"])
def test_settings_that_cannot_be_read(tmp_path: Path, command: str) -> None:
    arguments = write(tmp_path, "[server]\nport = 1\n")
    with pytest.raises(SystemExit, match=r"error: .*acb\.toml.*server\.port"):
        main([command, *arguments[1:]])
