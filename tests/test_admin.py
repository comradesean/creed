"""The owner's commands `accounts` and `grant`, called through the command line. The databases
and everybody in them are invented."""

import asyncio
import getpass
import hashlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AbstractAsyncContextManager, closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from psn_tickets import rpcn_key, rpcn_ticket
from ubi_accounts import make_account, sign_in

from acb.__main__ import main
from acb.admin import set_password
from acb.app import App
from acb.builds import v1_00
from acb.config import load_config
from acb.log import LEVELS, Levels, LogSettings, stop_logging
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import RegisterEx, RegisterExReply
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    LinkAccount,
    LinkAccountReply,
    UbiAccount,
)
from acb.messages.uplay_win import GetRewards, GetRewardsReply
from acb.own_command import options_for
from acb.sim import scenario
from acb.sim.client import Refused
from acb.sim.link import LossyLink
from acb.storage import (
    Accounts,
    Database,
    NewAccount,
    OwnedReward,
    StorageError,
    Units,
    passwords,
)
from acb.wire import AnyValue

CATALOG = """{"actions": [], "rewards": [
{"code": "ACBREWARD02", "name": "An \\u001b[31minvented outfit", "description": "", "tokenCost": 20,
 "rewardTypeName": "", "gameCode": ""},
{"code": "ACBREWARD05", "name": "An invented upgrade", "description": "", "tokenCost": 30,
 "rewardTypeName": "", "gameCode": ""}]}"""
OLD, NEW = "old secret 1", "new secret 2"
#: The console has what the commands say.
IN_FILE_ONLY = LogSettings(console=Levels(LEVELS["OFF"]))
UNSPACED = "newsecret2"  # argparse takes what has a space for no option
FIRST, SECOND, THIRD = "testplayer1", "testplayer2", "testplayer3"


class Owner:
    """The owner at the console, with a database in which testplayer1 and testplayer2 have the
    accounts 1 and 2 and testplayer3 has none. testplayer1 is bound to an account of RPCN."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self._capsys = capsys
        self.file = folder / "data" / "acb.sqlite"
        self.assets = folder / "assets"
        self.settings = folder / "acb.toml"
        self.settings.write_text(
            "[server]\ndata = 'data'\nassets = 'assets'\nruns = 'runs'\n", encoding="utf-8"
        )
        (self.assets / "uplay").mkdir(parents=True)
        (self.assets / "uplay" / "catalog.json").write_text(CATALOG, encoding="utf-8")

    def fill(self) -> None:
        with closing(Database(self.file)) as database:
            for number, name in enumerate((FIRST, SECOND, THIRD), 1):
                principal = database.players.principal_for(name)
                if name != THIRD:
                    new = NewAccount(name, f"player{number}@example.com")
                    make_account(database.accounts, new, principal, OLD)
            database.players.bind(65536, "RPCN", "987654321")

    def run(self, *arguments: str) -> str:
        main([*arguments, "--config", str(self.settings)])
        shown = self._capsys.readouterr()
        assert shown.err == ""
        for private in "example.com", "987654321", "scrypt", OLD, NEW:
            assert private not in shown.out
        return shown.out

    def error(self, *arguments: str) -> str:
        """The one line of a command that fails. It has changed nothing."""
        before = self.contents()
        with pytest.raises(SystemExit) as caught:
            main([*arguments, "--config", str(self.settings)])
        line = caught.value.code
        assert isinstance(line, str)  # which Python prints, and exits with 1
        assert line.startswith("error: ")
        assert "\n" not in line
        for private in "example.com", "987654321", "scrypt", OLD, NEW:
            assert private not in line
        assert self.contents() == before
        self._capsys.readouterr()
        return line

    def contents(self) -> list[str]:
        if not self.file.is_file():
            return []
        with closing(sqlite3.connect(self.file)) as raw:
            return list(raw.iterdump())

    def execute(self, sql: str, *values: object) -> None:
        with closing(sqlite3.connect(self.file, autocommit=True)) as raw:
            raw.execute(sql, values)

    def look[T](self, read: Callable[[Database], T]) -> T:
        with closing(Database(self.file)) as database:
            return read(database)

    def can_sign_in(self, login: str, password: str) -> bool:
        return self.look(lambda each: sign_in(each.accounts, login, password, 65538)) is not None


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(passwords, "_LOG_N", 4)


@pytest.fixture
def owner(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Owner:
    owner = Owner(tmp_path, capsys)
    owner.fill()
    return owner


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str | type[BaseException]]:
    """What the owner types at the prompts, the first first."""
    answers: list[str | type[BaseException]] = []

    def ask(prompt: str) -> str:
        answer = answers.pop(0)
        if isinstance(answer, str):
            return answer
        raise answer

    monkeypatch.setattr("acb.admin._has_console", lambda: True)
    monkeypatch.setattr(getpass, "getpass", ask)
    return answers


# accounts list


def test_the_list_has_each_player_with_account_and_binding(owner: Owner) -> None:
    owner.execute(
        "UPDATE players SET psn_issuer = '90a1b2c3', psn_account = '5' WHERE principal = 65537"
    )
    owner.execute("UPDATE accounts SET password = NULL WHERE account = 2")
    lines = [line.split() for line in owner.run("accounts", "list").splitlines()]
    assert lines[1:] == [
        ["65536", f'"{FIRST}"', "RPCN", "1", f'"{FIRST}"'],
        ["65537", f'"{SECOND}"', "issuer", "90a1b2c3", "2", "locked", f'"{SECOND}"'],
        ["65538", f'"{THIRD}"', "not", "bound", "none"],
    ]


def test_an_account_that_nobody_is_signed_in_to_is_listed(owner: Owner) -> None:
    owner.execute("DELETE FROM account_links WHERE account = 2")
    owner.execute("UPDATE accounts SET password = NULL WHERE account = 2")
    *_, heading, last = owner.run("accounts", "list").splitlines()
    assert "no player" in heading
    assert last.split() == ["2", "locked", f'"{SECOND}"']


def test_a_binding_without_its_issuer_is_one(owner: Owner) -> None:
    owner.execute("UPDATE players SET psn_issuer = NULL WHERE principal = 65536")
    assert "unknown network" in owner.run("accounts", "list")


def test_an_empty_list_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    owner = Owner(tmp_path, capsys)
    Database(owner.file).close()
    assert "no players" in owner.run("accounts", "list")


@pytest.mark.parametrize(
    "hidden",
    [
        "\x1b",
        "\r",
        "\n",
        "\x9b",
        "\u200b",
        "\u202e",
        "\xa0",
        "\u3164",
        "\u2800",
        "\ufe0f",
        "\U000e0100",
    ],
)
def test_nothing_invisible_reaches_the_terminal(owner: Owner, hidden: str) -> None:
    owner.execute("UPDATE players SET name = ? WHERE principal = 65536", f"a{hidden}b ")
    owner.execute("UPDATE accounts SET username = ? WHERE account = 1", f"c{hidden}d")
    shown = owner.run("accounts", "list")
    assert len(shown.splitlines()) == 4
    assert hidden not in shown.replace("\n", "")
    code = f"\\u{{{ord(hidden):x}}}"
    assert f'"a{code}b "' in shown
    assert f'"c{code}d"' in shown


def test_a_name_cannot_pretend_to_be_escaped(owner: Owner) -> None:
    owner.execute("UPDATE players SET name = ? WHERE principal = 65536", 'a"\\u{1b}')
    assert '"a\\"\\\\u{1b}"' in owner.run("accounts", "list")


# accounts set-password


@pytest.mark.parametrize("login", [FIRST, "TestPlayer1 ", "player1@example.com", "1"])
def test_a_new_password(owner: Owner, typed: list[str], login: str) -> None:
    typed += [NEW, NEW]
    shown = owner.run("accounts", "set-password", login)
    assert "account 1 " in shown
    *_, last = shown.splitlines()
    assert f'player 65536 "{FIRST}"' in last  # who stays signed in
    assert "--sign-out" in last
    assert owner.look(lambda each: each.accounts.of_player(65536)) is not None
    assert owner.can_sign_in(FIRST, NEW)
    assert not owner.can_sign_in(FIRST, OLD)
    assert owner.can_sign_in(SECOND, OLD)


def test_a_new_password_unlocks_the_account(owner: Owner, typed: list[str]) -> None:
    owner.execute("UPDATE accounts SET password = NULL WHERE account = 1")
    typed += [NEW, NEW]
    assert "no longer locked" in owner.run("accounts", "set-password", FIRST)
    assert owner.can_sign_in(FIRST, NEW)


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ([NEW, NEW + "3"], "not the same"),
        ([""], "digit"),
        (["no digits"], "digit"),
        (["123456"], "digit"),
        (["invented-secret12"], "at most 16 characters"),
        ([f"X{FIRST.upper()}X"], "username"),
        (["secret 1\x16"], "Ctrl+V"),
        (["secret 1\u200b"], "Ctrl+V"),
        ([EOFError], "no password"),
        ([NEW, KeyboardInterrupt], "no password"),
    ],
)
def test_a_password_that_is_not_taken(
    owner: Owner, typed: list[object], answers: list[object], expected: str
) -> None:
    typed += answers
    assert expected in owner.error("accounts", "set-password", FIRST)
    assert typed == []


@pytest.mark.parametrize("signed_in", [True, False])
def test_whose_account_it_is_is_shown_before_the_password_is_asked(
    owner: Owner, monkeypatch: pytest.MonkeyPatch, signed_in: bool
) -> None:
    owner.execute("UPDATE players SET name = 'a\u200bb' WHERE principal = 65536")
    if not signed_in:
        owner.execute("DELETE FROM account_links")
    said: list[str] = []
    before: list[str] = []

    def ask(prompt: str) -> str:
        before[:] = before or said
        return NEW

    monkeypatch.setattr("acb.admin._has_console", lambda: True)
    monkeypatch.setattr(getpass, "getpass", ask)
    set_password(load_config(owner.settings), "player1@example.com", said.append)
    text = "\n".join(before)
    assert f'account 1 "{FIRST}"' in text
    assert ('player 65536 "a\\u{200b}b"' in text) is signed_in
    assert ("no player is signed in" in text) is not signed_in
    assert "\u200b" not in "".join(said)


def test_a_new_password_that_signs_everybody_out(owner: Owner, typed: list[str]) -> None:
    owner.look(lambda each: sign_in(each.accounts, FIRST, OLD, 65538))
    typed += [NEW, NEW]
    last = owner.run("accounts", "set-password", FIRST, "--sign-out").splitlines()[-1]
    assert f'player 65536 "{FIRST}"' in last
    assert f'player 65538 "{THIRD}"' in last
    for principal, account in (65536, None), (65537, 2), (65538, None):
        found = owner.look(lambda each, who=principal: each.accounts.of_player(who))
        assert (found and found.account) == account
    assert owner.can_sign_in(FIRST, NEW)


def test_signing_out_when_nobody_is_signed_in(owner: Owner, typed: list[str]) -> None:
    owner.execute("DELETE FROM account_links WHERE account = 1")
    typed += [NEW, NEW]
    shown = owner.run("accounts", "set-password", FIRST, "--sign-out")
    assert "Nobody was signed in" in shown.splitlines()[-1]


def test_a_failed_sign_out_leaves_the_old_password(owner: Owner, typed: list[str]) -> None:
    owner.execute(
        "CREATE TRIGGER full BEFORE DELETE ON account_links"
        " BEGIN SELECT RAISE(FAIL, 'disk full'); END"
    )
    typed += [NEW, NEW]
    assert "disk full" in owner.error("accounts", "set-password", FIRST, "--sign-out")
    assert owner.can_sign_in(FIRST, OLD)


def test_a_hash_without_memory_is_told_on_one_line(
    owner: Owner, typed: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object, **__: object) -> bytes:
        raise ValueError("memory limit exceeded")

    typed += [NEW, NEW]
    with monkeypatch.context() as small:
        small.setattr(hashlib, "scrypt", full)
        line = owner.error("accounts", "set-password", FIRST)
    assert "not enough memory" in line
    assert "nothing was changed" in line
    assert owner.can_sign_in(FIRST, OLD)


@pytest.mark.parametrize("option", [[], ["--sign-out"]], ids=["", "sign-out"])
def test_who_stays_signed_in_is_read_before_the_password_is_kept(
    owner: Owner, typed: list[str], monkeypatch: pytest.MonkeyPatch, option: list[str]
) -> None:
    """If that fails, the command says that nothing was changed, and so it has to be."""
    signed_in, asked = Accounts.signed_in, []

    def failing(self: Accounts, account: int) -> list[tuple[int, str]]:
        asked.append(account)
        if len(asked) == 2:  # the first is before the password is asked for
            raise StorageError("disk I/O error")
        return signed_in(self, account)

    monkeypatch.setattr(Accounts, "signed_in", failing)
    typed += [NEW, NEW]
    line = owner.error("accounts", "set-password", FIRST, *option)
    assert "disk I/O error" in line
    assert "nothing was changed" in line
    assert len(asked) == 2


def test_nobody_is_signed_out_whom_the_game_would_not_let_in_again(
    owner: Owner, typed: list[str]
) -> None:
    with owner.settings.open("a", encoding="utf-8") as settings:
        settings.write("[accounts]\nsign_in_screen = false\n")
    line = owner.error("accounts", "set-password", FIRST, "--sign-out")
    assert "accounts.sign_in_screen" in line
    typed += [NEW, NEW]
    owner.run("accounts", "set-password", FIRST)


def test_an_unknown_account_is_told_before_a_password_is_asked(
    owner: Owner, typed: list[str]
) -> None:
    for login in "testplayer9", "player9@example.com", "9", "0", "9" * 5000, "", "\ud800":
        assert "no account" in owner.error("accounts", "set-password", login)


def test_a_login_that_fits_two_accounts(owner: Owner, typed: list[str]) -> None:
    owner.execute("UPDATE accounts SET username = '1', username_key = '1' WHERE account = 2")
    line = owner.error("accounts", "set-password", "1")
    assert f'account 1 "{FIRST}"' in line
    assert 'account 2 "1"' in line
    # An old database may have a username that is somebody else's e-mail address.
    owner.execute("UPDATE accounts SET username_key = 'player1@example.com' WHERE account = 2")
    line = owner.error("accounts", "set-password", "player1@example.com")
    assert "account 1 " in line
    assert "account 2 " in line


@pytest.mark.parametrize(
    "arguments",
    [[FIRST, NEW], [FIRST, "--config", "x", NEW], [FIRST, f"--password={UNSPACED}"]],
    ids=len,
)
def test_a_password_as_an_argument_is_refused_and_not_repeated(
    owner: Owner, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["accounts", "set-password", *arguments, "--config", str(owner.settings)])
    assert caught.value.code == 2
    shown = capsys.readouterr()
    assert "not an argument" in shown.err
    assert NEW not in shown.err + shown.out
    assert UNSPACED not in shown.err + shown.out
    assert owner.can_sign_in(FIRST, OLD)


@pytest.mark.parametrize("source", ["nothing", "file"])
def test_without_a_console_there_is_no_prompt(owner: Owner, tmp_path: Path, source: str) -> None:
    answers = tmp_path / "answers.txt"
    answers.write_text(f"{NEW}\n{NEW}\n", encoding="ascii")
    with open(os.devnull if source == "nothing" else answers, "rb") as stdin:
        done = subprocess.run(
            [sys.executable, "-m", "acb", "accounts", "set-password", FIRST]
            + ["--config", str(owner.settings)],
            stdin=stdin,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    assert (done.returncode, done.stdout) == (1, "")
    [line] = done.stderr.splitlines()
    assert line.startswith("error: ")
    assert "console" in line
    assert owner.can_sign_in(FIRST, OLD)


def test_getpass_may_not_fall_back_to_an_echo(
    owner: Owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As it does with a warning if it finds no way to hide what is typed."""
    monkeypatch.setattr("acb.admin._has_console", lambda: True)
    monkeypatch.setattr(getpass, "getpass", getpass.fallback_getpass)  # type: ignore[attr-defined]
    assert "console" in owner.error("accounts", "set-password", FIRST)


@pytest.mark.parametrize("option", [[], ["--sign-out"]], ids=["", "sign-out"])
def test_the_password_is_hashed_before_the_lock(
    owner: Owner, typed: list[str], monkeypatch: pytest.MonkeyPatch, option: list[str]
) -> None:
    hash_password = passwords.hash_password

    def hashing(password: str) -> str:
        with closing(sqlite3.connect(owner.file, timeout=0, autocommit=True)) as server:
            server.execute("BEGIN IMMEDIATE")
            server.execute("ROLLBACK")
        return hash_password(password)

    monkeypatch.setattr("acb.storage.accounts.hash_password", hashing)
    typed += [NEW, NEW]
    owner.run("accounts", "set-password", FIRST, *option)
    assert owner.can_sign_in(FIRST, NEW)


# accounts release


@pytest.mark.parametrize("player", [FIRST, "65536"])
def test_release(owner: Owner, player: str) -> None:
    shown = owner.run("accounts", "release", player)
    assert f'player 65536 "{FIRST}"' in shown
    assert "RPCN" in shown
    assert "keeps playing" in shown
    assert owner.look(lambda each: each.players.psn_account(65536)) is None
    assert owner.look(lambda each: each.players.bind(65537, "RPCN", "987654321"))


def test_who_is_not_bound_cannot_be_released(owner: Owner) -> None:
    assert "not bound" in owner.error("accounts", "release", SECOND)


# grant


def test_granting_privileges(owner: Owner) -> None:
    owner.run("grant", "privilege", FIRST, "1000")
    shown = owner.run("grant", "privilege", "65536", "1004", "1000", "1004")
    assert owner.look(lambda each: each.players.privileges(65536)) == [1000, 1004]
    assert owner.look(lambda each: each.players.privileges(65537)) == []
    given, before, *_ = shown.splitlines()
    assert "1004" in given and "1000" not in given
    assert "1000" in before and "1004" not in before


@pytest.mark.parametrize("wrong", ["2", "1009", "-1", "LGS01", "9" * 5000, "\u0661", ""])
def test_an_unknown_privilege_changes_nothing(owner: Owner, wrong: str) -> None:
    assert "--list" in owner.error("grant", "privilege", FIRST, "1000", wrong)


def test_the_list_of_privileges(owner: Owner) -> None:
    lines = owner.run("grant", "privilege", "--list").splitlines()
    numbers = [line.split()[0] for line in lines]
    assert numbers == ["1", *(str(number) for number in range(1000, 1009))]
    assert "Helmschmied" in lines[5]


def test_granting_units(owner: Owner) -> None:
    assert "has 50 units" in owner.run("grant", "units", FIRST, "50")
    assert "has 30 units" in owner.run("grant", "units", "65536", "-20")
    owner.run("grant", "units", SECOND, "1000000")
    assert owner.look(lambda each: each.units.balance(1)) == 30
    with closing(sqlite3.connect(owner.file)) as raw:
        entries = raw.execute(
            "SELECT account, delta, kind, code, note != '' FROM ledger"
        ).fetchall()
    assert entries == [
        (1, 50, "grant", "", 1),
        (1, -20, "grant", "", 1),
        (2, 1_000_000, "grant", "", 1),
    ]


def test_a_debt_is_told_until_it_is_paid(owner: Owner) -> None:
    for amount, total in ("30", 30), ("-80", -50), ("10", -40), ("40", 0), ("5", 5):
        shown = owner.run("grant", "units", FIRST, amount)
        assert f"has {max(total, 0)} units" in shown
        assert (f"{total}" in shown) and ("sum" in shown) is (total < 0)


@pytest.mark.parametrize(
    "amount", ["0", "1000001", "-1000001", "ten", "1.5", "1_0", "", "9" * 5000]
)
def test_an_amount_that_is_refused(owner: Owner, amount: str) -> None:
    assert "1,000,000" in owner.error("grant", "units", FIRST, amount)


def test_granting_rewards(owner: Owner) -> None:
    owner.run("grant", "reward", FIRST, "ACBREWARD05")
    given, before, *_ = owner.run(
        "grant", "reward", FIRST, "ACBREWARD02", "ACBREWARD05"
    ).splitlines()
    assert "ACBREWARD02" in given and "ACBREWARD05" not in given
    assert "ACBREWARD05" in before
    owned = owner.look(lambda each: each.units.owned(1))
    assert owned == [OwnedReward("ACBREWARD02", "PS3"), OwnedReward("ACBREWARD05", "PS3")]
    assert owner.look(lambda each: each.units.balance(1)) == 0
    with closing(sqlite3.connect(owner.file)) as raw:
        assert raw.execute("SELECT count(*) FROM ledger").fetchone() == (0,)


def test_an_unknown_reward_changes_nothing(owner: Owner) -> None:
    line = owner.error("grant", "reward", FIRST, "ACBREWARD02", "ACBREWARD99\x1b")
    assert '"ACBREWARD99\\u{1b}"' in line
    assert "--list" in line


def test_the_list_of_rewards(owner: Owner) -> None:
    _, first, second = owner.run("grant", "reward", "--list").splitlines()
    assert first.split()[:2] == ["ACBREWARD02", "20"]
    assert "\x1b" not in first
    assert second.split() == ["ACBREWARD05", "30", '"An', "invented", 'upgrade"']


def test_a_catalog_that_cannot_be_used(owner: Owner) -> None:
    catalog = owner.assets / "uplay" / "catalog.json"
    catalog.write_text("[]", encoding="utf-8")
    assert "catalog.json" in owner.error("grant", "reward", FIRST, "ACBREWARD02")
    catalog.unlink()
    assert "catalog.json" in owner.error("grant", "reward", "--list")


@pytest.mark.parametrize("what", [("units", "5"), ("reward", "ACBREWARD02")])
def test_units_and_rewards_need_an_account(owner: Owner, what: tuple[str, str]) -> None:
    line = owner.error("grant", what[0], THIRD, what[1])
    assert "Ubisoft account" in line
    owner.run("grant", "privilege", THIRD, "1000")  # which belongs to the player


@pytest.mark.parametrize(
    "arguments", [[], [FIRST], ["--list", FIRST], ["--list", FIRST, "1000"]], ids=str
)
@pytest.mark.parametrize("what", ["privilege", "reward"])
def test_a_list_or_a_player_with_something(owner: Owner, what: str, arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["grant", what, *arguments, "--config", str(owner.settings)])
    assert caught.value.code == 2


# Who is meant

COMMANDS = [
    ("accounts", "release", "{}"),
    ("grant", "privilege", "{}", "1000"),
    ("grant", "units", "{}", "5"),
    ("grant", "reward", "{}", "ACBREWARD02"),
]


@pytest.mark.parametrize("command", COMMANDS, ids=lambda each: each[1])
def test_who_is_nobody_or_two(owner: Owner, command: tuple[str, ...]) -> None:
    def error(player: str) -> str:
        return owner.error(*(each.format(player) for each in command))

    for player in "testplayer9", "TestPlayer1", "7", "-1", "9" * 5000, "", "\ud800":
        assert "no such player" in error(player)
    owner.execute("UPDATE players SET name = '65536' WHERE principal = 65537")
    line = error("65536")
    assert 'player 65537 "65536"' in line
    assert f'player 65536 "{FIRST}"' in line


def test_a_name_of_digits_only(owner: Owner) -> None:
    owner.execute("UPDATE players SET name = '1234' WHERE principal = 65537")
    owner.run("grant", "privilege", "1234", "1000")
    owner.run("grant", "privilege", "65537", "1001")
    assert owner.look(lambda each: each.players.privileges(65537)) == [1000, 1001]


# The database

ALL = [
    ("accounts", "list"),
    ("accounts", "set-password", FIRST),
    ("accounts", "release", FIRST),
    ("grant", "privilege", FIRST, "1000"),
    ("grant", "units", FIRST, "5"),
    ("grant", "reward", FIRST, "ACBREWARD02"),
]
every_command = pytest.mark.parametrize("command", ALL, ids=lambda each: each[1])


@every_command
def test_no_command_makes_a_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: tuple[str, ...]
) -> None:
    owner = Owner(tmp_path, capsys)
    line = owner.error(*command)
    assert "acb.sqlite" in line
    assert "start the server" in line
    assert not (tmp_path / "data").exists()
    owner.file.parent.mkdir()
    owner.error(*command)
    assert list(owner.file.parent.iterdir()) == []


@every_command
@pytest.mark.parametrize(
    ("version", "expected"), [(0, "start the server"), (2, "start the server"), (99, "newer")]
)
def test_a_database_of_another_schema_is_left_alone(
    owner: Owner, command: tuple[str, ...], version: int, expected: str
) -> None:
    owner.execute(f"PRAGMA user_version = {version}")
    owner.execute("PRAGMA journal_mode = DELETE")
    before = owner.file.read_bytes()
    assert expected in owner.error(*command)
    assert owner.file.read_bytes() == before


@every_command
def test_a_file_that_is_no_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: tuple[str, ...]
) -> None:
    owner = Owner(tmp_path, capsys)
    owner.file.parent.mkdir()
    owner.file.write_bytes(b"something else" * 100)
    with pytest.raises(SystemExit, match=r"^error: .*not a database$"):
        main([*command, "--config", str(owner.settings)])


@pytest.fixture
def locked(owner: Owner) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(owner.file, autocommit=True, check_same_thread=False)) as server:
        server.execute("BEGIN IMMEDIATE")
        yield server


@pytest.mark.parametrize("command", ALL[1:], ids=lambda each: each[1])
def test_a_database_that_stays_locked(
    owner: Owner,
    locked: sqlite3.Connection,
    typed: list[str],
    command: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.admin.WAIT", 0.1)
    typed += [NEW, NEW]
    line = owner.error(*command)
    assert "locked" in line
    assert "nothing was changed" in line


def test_a_command_waits_longer_than_the_server(owner: Owner, locked: sqlite3.Connection) -> None:
    end = threading.Timer(1.5, locked.execute, ("ROLLBACK",))
    end.start()
    owner.run("grant", "privilege", FIRST, "1000")
    end.join()
    assert owner.look(lambda each: each.players.privileges(65536)) == [1000]


def test_a_failure_halfway_changes_nothing(owner: Owner) -> None:
    owner.execute(
        "CREATE TRIGGER full BEFORE INSERT ON privileges WHEN NEW.privilege = 1001"
        " BEGIN SELECT RAISE(FAIL, 'disk full'); END"
    )
    assert "disk full" in owner.error("grant", "privilege", FIRST, "1000", "1001")


def test_the_exit_status_and_the_one_line(owner: Owner) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "acb", "grant", "units", "testplayer9", "5"]
        + ["--config", str(owner.settings)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert (done.returncode, done.stdout) == (1, "")
    assert len(done.stderr.splitlines()) == 1


# While the server runs


@pytest.fixture
def served(owner: Owner) -> Iterator[Owner]:
    """With what the server itself needs, on free ports."""
    tree = owner.assets / "gamesettings" / Path(v1_00.BUILD.settings_archive).stem
    tree.mkdir(parents=True)
    (tree / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
    yield owner
    stop_logging()


def run_server(owner: Owner, test: Callable[[App], Awaitable[None]], trust: str = "off") -> None:
    async def limited() -> None:
        config = replace(
            load_config(owner.settings),
            login_port=0,
            secure_port=0,
            http_port=0,
            ticket_trust=trust,
            logging=IN_FILE_ONLY,
        )
        async with App(config) as server:
            await test(server)

    asyncio.run(asyncio.wait_for(limited(), 30))


def signed_in(server: App, name: str) -> AbstractAsyncContextManager[scenario.Player]:
    address = scenario.ServerAddress("127.0.0.1", server.http_port)
    link = LossyLink(0, duplicate=0, reorder=0, seed=1)
    return scenario.signed_in(address, link, lambda _: None, name)


def test_a_grant_is_seen_by_a_running_app(served: Owner) -> None:
    async def has(player: scenario.Player) -> tuple[list[int], list[str]]:
        extras = await player.ask(GetPrivileges(), GetPrivilegesReply)
        rewards = await player.ask(GetRewards(), GetRewardsReply)
        return [each.id for each in extras.privileges], [each.code for each in rewards.rewards]

    async def test(server: App) -> None:
        async with signed_in(server, FIRST) as player:
            await player.register()
            assert await has(player) == ([], [])
            for command in ("privilege", "1000"), ("reward", "ACBREWARD02"), ("units", "5"):
                await asyncio.to_thread(served.run, "grant", command[0], FIRST, command[1])
            assert await has(player) == ([1000], ["ACBREWARD02"])

    run_server(served, test)
    assert served.look(lambda each: each.units.balance(1)) == 5


def test_a_sign_out_is_seen_by_a_running_app(served: Owner, typed: list[str]) -> None:
    async def test(server: App) -> None:
        async with signed_in(server, FIRST) as player:
            await player.register()
            await player.ask(GetAccount(), GetAccountReply)
            typed.extend([NEW, NEW])
            command = "accounts", "set-password", FIRST, "--sign-out"
            await asyncio.to_thread(served.run, *command)
            assert not (await player.ask(GetAccount(), GetAccountReply)).exists
            with pytest.raises(Refused):
                await player.ask(LinkAccount(login=FIRST, password=OLD), LinkAccountReply)
            await player.ask(LinkAccount(login=FIRST, password=NEW), LinkAccountReply)
            assert (await player.ask(GetAccount(), GetAccountReply)).exists

    run_server(served, test)


def test_a_grant_waits_while_the_server_makes_an_account(
    served: Owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account, its units and the rest are one transaction. The hash comes before it, and
    during that a grant need not wait."""
    credit = Units.credit
    hash_password = passwords.hash_password
    hashing, writing, granted = threading.Event(), threading.Event(), threading.Event()
    order: list[str] = []  # as two readings of a clock can be equal

    def hashed(password: str) -> str:
        hashing.set()
        assert granted.wait(10)
        order.append("hashed")
        return hash_password(password)

    def slowly(self: Units, *values: Any) -> None:
        writing.set()
        time.sleep(1.5)  # more than the server itself would wait
        order.append("written")
        credit(self, *values)

    def grant() -> None:
        assert hashing.wait(10)
        served.run("grant", "privilege", FIRST, "1000")
        order.append("granted 1000")
        granted.set()
        assert writing.wait(10)
        served.run("grant", "privilege", FIRST, "1001")
        order.append("granted 1001")

    async def test(server: App) -> None:
        async with signed_in(server, THIRD) as player:
            await player.register()
            form = UbiAccount(
                username=THIRD,
                password=OLD,
                email="player3@example.com",
            )
            reply, _ = await asyncio.gather(
                player.ask(CreateAccount(account=form), CreateAccountReply),
                asyncio.to_thread(grant),
            )
            assert reply.problems == []

    monkeypatch.setattr("acb.services.account.hash_password", hashed)
    monkeypatch.setattr(Units, "credit", slowly)
    run_server(served, test)
    assert order == ["granted 1000", "hashed", "written", "granted 1001"]
    assert served.look(lambda each: each.players.privileges(65536)) == [1000, 1001]
    made = served.look(lambda each: each.accounts.by_username(THIRD))
    assert made is not None
    assert served.look(lambda each: each.units.balance(made.account)) == 10


def test_a_changed_online_id_after_a_release(served: Owner) -> None:
    key = rpcn_key()
    (served.assets / "ticket_public.pem").write_bytes(key.pem)

    async def register(player: scenario.Player, name: str) -> None:
        ticket = AnyValue("SonyNPTicket", rpcn_ticket(key, name, 987654321))
        await player.ask(RegisterEx(urls=[player.url], login_data=ticket), RegisterExReply)

    async def test(server: App) -> None:
        async with signed_in(server, "testplayer4") as player:
            with pytest.raises(Refused):
                await register(player, "testplayer4")
            await asyncio.to_thread(served.run, "accounts", "release", FIRST)
            await register(player, "testplayer4")
            shown = await asyncio.to_thread(served.run, "accounts", "list")
            assert [line.split()[2] for line in shown.splitlines()[1:]].count("RPCN") == 1
            assert "RPCN" in shown.splitlines()[-1]

    run_server(served, test, "enforce")


def test_a_command_in_a_text_has_the_settings_that_were_named(owner: Owner) -> None:
    """Without them it would look into another database, or into none."""
    named = options_for(owner.settings)
    for arguments, command in (
        (["accounts", "release", "testplayer9"], "accounts list"),
        (["accounts", "set-password", "testplayer9"], "accounts list"),
        (["grant", "privilege", FIRST, "1234"], "grant privilege --list"),
        (["grant", "reward", FIRST, "nothing"], "grant reward --list"),
    ):
        assert f"-m acb {command}{named} shows all" in owner.error(*arguments)
