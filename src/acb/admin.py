"""The owner's commands `accounts` and `grant`.

They work on the server's database, also while the server runs. It asks the database each time,
so it needs no word of a change. They hold the lock of the file as shortly as they can: the
server waits only a second for it. What they print may name players and accounts, but shows no
e-mail address, no password, no hash and no number of a PSN account.
"""

import getpass
import re
import sys
import warnings
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager

from acb.config import Config
from acb.formats.catalog import PLATFORM, Catalog
from acb.formats.npticket import RPCN
from acb.messages.privileges import PrivilegeKey
from acb.own_command import own_command
from acb.services.caller import is_player_name
from acb.startup import catalog_file, database_file, uplay_catalog
from acb.storage import (
    Account,
    AccountProblem,
    Accounts,
    Database,
    Players,
    StorageError,
    password_problems,
    spelling_key,
)

#: Seconds to wait for the lock. The server holds it for one transaction at a time, and hashes no
#: password in it.
WAIT = 10.0
_MOST_UNITS = 1_000_000  # to give or to take at once
_NOTE = "changed by the owner of the server"  # of an entry in the ledger

# As much as a number of SQLite holds in any case.
_NUMBER = re.compile(r"[1-9][0-9]{0,17}")
_AMOUNT = re.compile(r"[+-]?[0-9]{1,18}")
#: Characters that Python calls printable, but that show nothing.
_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
    "\U000e0100-\U000e01ef]"
)

# docs/services.md, "Privileges, 0x23".
_PRIVILEGES = {
    PrivilegeKey.PLAY_ONLINE: "play online; the game never looks at it",
    PrivilegeKey.LGS01: "Trajan's Market",
    PrivilegeKey.LGS02: "the Aqueducts",
    PrivilegeKey.LGS03: "not known",
    PrivilegeKey.LGS04: "not known",
    PrivilegeKey.SKIN01: "Helmschmied Drachen Armor",
    PrivilegeKey.SKIN02: "Harlequin",
    PrivilegeKey.SKIN03: "Officer",
    PrivilegeKey.SKIN04: "not known",
    PrivilegeKey.UPLAY: "not known",
}

_PASSWORD_RULES = {
    AccountProblem.PASSWORD_FORMAT: "it must have a digit, something that is no digit, and at "
    "most 16 characters",
    AccountProblem.NAME_IN_PASSWORD: "it must not hold the username",
}

_NO_CONSOLE = (
    "a password can only be typed in a console window, such as that of PowerShell, where it can be "
    "hidden. Nothing was changed"
)

Say = Callable[[str], None]


class CommandFailed(Exception):
    """Nothing was changed; the message says why, in one line."""


# accounts


def list_accounts(config: Config, say: Say) -> None:
    """Each player with its account, and then the accounts that no player is signed in to."""
    with _opened(config) as database:
        players = [
            (
                str(principal),
                shown(name),
                _binding(database.players.psn_account(principal)),
                database.accounts.of_player(principal),
            )
            for principal, name in database.players.all()
        ]
        accounts = database.accounts.all()
    if players:
        rows = [("PLAYER", "NAME", "BOUND TO", "ACCOUNT")]
        for number, name, binding, account in players:
            rows.append((number, name, binding, "none" if account is None else _row(account)))
        for line in table(rows):
            say(line)
    else:
        say("there are no players yet")
    used = {account.account for *_, account in players if account is not None}
    if unused := [account for account in accounts if account.account not in used]:
        say("Accounts that no player is signed in to:")
        for account in unused:
            say(_row(account))


def set_password(config: Config, login: str, say: Say, *, sign_out: bool = False) -> None:
    """Asks for the password twice. It may take its time: the database is not locked meanwhile.

    `sign_out` also signs out every player who is signed in to the account.
    """
    if sign_out and not config.sign_in_screen:
        raise CommandFailed(
            "accounts.sign_in_screen is false in the settings, so the game would not ask who is "
            "signed out to sign in again: --sign-out needs it to be true. Nothing was changed"
        )
    with _opened(config) as database:
        account = _account(config, database.accounts, login)
        if not _has_console():
            raise CommandFailed(_NO_CONSOLE)
        named = f"account {account.account} {shown(account.username)}"
        players = _players(database.accounts.signed_in(account.account))
        here = f"signed in to it: {players}" if players else "no player is signed in to it"
        say(f"This is {named}; {here}.")
        say("The new password is not shown while you type.")
        password = _asked("New password: ")
        if not password.isprintable():
            raise CommandFailed(
                "the password has a character that cannot be seen. Pasting with Ctrl+V does not "
                "work here: type it. Nothing was changed"
            )
        if problems := password_problems(password, account.username):
            reasons = ", and ".join(_PASSWORD_RULES[each] for each in problems)
            raise CommandFailed(f"this password will not do: {reasons}. Nothing was changed")
        if _asked("The same again: ") != password:
            raise CommandFailed("the two were not the same, so nothing was changed")
        # Who it is now, as the owner may have taken a while.
        try:
            signed_in = database.accounts.set_password(account.account, password, sign_out=sign_out)
        except MemoryError as error:
            raise CommandFailed(
                f"{error}, so nothing was changed. Close other programs and try again"
            ) from None
    unlocked = ", which is no longer locked" if account.locked else ""
    say(f"The new password is set for {named}{unlocked}.")
    if sign_out and signed_in:
        say(
            "Until they sign in again, they earn no units and have no rewards. Signed out: "
            f"{_players(signed_in)}."
        )
    elif sign_out:
        say("Nobody was signed in to it.")
    elif signed_in:
        say(
            "Whoever is signed in stays so, also after a restart; --sign-out would end that. "
            f"Still signed in: {_players(signed_in)}."
        )


def release(config: Config, player: str, say: Say) -> None:
    """Ends the binding of a player to a PSN account."""
    with _opened(config) as database, database.transaction():
        principal, name = _player(config, database.players, player)
        issuer = database.players.release(principal)
        if issuer is None:
            raise CommandFailed(
                f"player {principal} {shown(name)} is not bound to a PSN account, so nothing was "
                "changed"
            )
    say(
        f"player {principal} {shown(name)} is no longer bound to its PSN account "
        f"({_network(issuer)})."
    )
    say(
        "The next valid ticket for this name binds the player again, whoever brings it, and that "
        "account then owns what is stored here."
    )
    say("Whoever is online as this player keeps playing until the next registration.")


# grant


def list_privileges(say: Say) -> None:
    rows = [(str(int(key)), key.name, _PRIVILEGES[key]) for key in PrivilegeKey]
    for line in table(rows):
        say(line)


def list_rewards(config: Config, say: Say) -> None:
    rows = [("CODE", "UNITS", "NAME")]
    rows += [(each.code, str(each.price), shown(each.name)) for each in _catalog(config).rewards]
    for line in table(rows):
        say(line)


def grant_privileges(config: Config, player: str, numbers: Sequence[str], say: Say) -> None:
    """All of them or none."""
    known = {str(int(key)) for key in PrivilegeKey}
    wanted = _wanted(config, numbers, known, "privilege")
    with _opened(config) as database, database.transaction():
        principal, name = _player(config, database.players, player)
        new = [each for each in wanted if database.players.grant(principal, int(each))]
    _say_given(f"player {principal} {shown(name)}", wanted, new, say)


def grant_rewards(config: Config, player: str, codes: Sequence[str], say: Say) -> None:
    """All of them or none, and without an entry in the ledger."""
    wanted = _wanted(config, codes, {each.code for each in _catalog(config).rewards}, "reward")
    with _opened(config) as database, database.transaction():
        account = _account_of(config, database, player)
        new = [each for each in wanted if database.units.give(account.account, each, PLATFORM)]
    _say_given(f"account {account.account} {shown(account.username)}", wanted, new, say)


def grant_units(config: Config, player: str, amount: str, say: Say) -> None:
    delta = int(amount) if _AMOUNT.fullmatch(amount) else 0
    if not delta or abs(delta) > _MOST_UNITS:
        raise CommandFailed(
            f"AMOUNT must be a whole number from -{_MOST_UNITS:,} to {_MOST_UNITS:,}, and not 0. "
            "Nothing was changed"
        )
    with _opened(config) as database, database.transaction():
        account = _account_of(config, database, player)
        database.units.credit(account.account, delta, _NOTE)
        total = database.units.total(account.account)
    say(f"account {account.account} {shown(account.username)} now has {max(total, 0)} units.")
    if total < 0:
        say(
            f"The sum of all it got and spent is {total}, so the next {-total} units that it gets "
            "only make up for that."
        )


def _wanted(config: Config, given: Sequence[str], known: set[str], what: str) -> list[str]:
    """What the owner asked for, each once."""
    if unknown := [each for each in given if each not in known]:
        raise CommandFailed(
            f"there is no {what} {', '.join(map(shown, unknown))}, so nothing was changed. "
            f"{own_command(f'grant {what} --list', config.named)} shows all"
        )
    return list(dict.fromkeys(given))


def _say_given(who: str, wanted: list[str], new: list[str], say: Say) -> None:
    if new:
        say(f"{who} was given {', '.join(new)}.")
    if old := [each for each in wanted if each not in new]:
        say(f"{who} already had {', '.join(old)}.")
    if new:
        say("The game asks what a player has when it starts, so a running game must be restarted.")


def _catalog(config: Config) -> Catalog:
    catalog = uplay_catalog(config)
    if catalog is None:
        raise CommandFailed(f"there is no {catalog_file(config)}, so there are no rewards")
    return catalog


# The database, and who is meant


@contextmanager
def _opened(config: Config) -> Iterator[Database]:
    file = database_file(config)
    assert file is not None  # settings from a file, and the defaults, always have one
    try:
        database = Database(file, create=False, wait=WAIT)
    except StorageError as error:
        raise CommandFailed(str(error)) from None
    with closing(database):
        try:
            yield database
        except StorageError as error:
            raise CommandFailed(f"{file} cannot be used, so nothing was changed: {error}") from None


def _player(config: Config, players: Players, text: str) -> tuple[int, str]:
    """The number and the name of the player who has this name or this number."""
    found = {}
    # What no player can be called may be no valid text either, which SQLite does not take.
    if is_player_name(text) and (principal := players.principal_of(text)) is not None:
        found[principal] = text
    if _NUMBER.fullmatch(text) and (name := players.name_of(int(text))) is not None:
        found[int(text)] = name
    if not found:
        raise CommandFailed(
            "there is no such player, so nothing was changed. "
            f"{own_command('accounts list', config.named)} shows all"
        )
    if len(found) > 1:
        raise CommandFailed(
            _two([f"player {principal} {shown(name)}" for principal, name in found.items()])
        )
    [player] = found.items()
    return player


def _account_of(config: Config, database: Database, player: str) -> Account:
    principal, name = _player(config, database.players, player)
    account = database.accounts.of_player(principal)
    if account is None:
        raise CommandFailed(
            f"player {principal} {shown(name)} is signed in to no Ubisoft account, which is what "
            "units and rewards belong to. Nothing was changed"
        )
    return account


def _account(config: Config, accounts: Accounts, login: str) -> Account:
    """The account with this e-mail address, username or number."""
    found = []
    # As in `_player`.
    if spelling_key(login).isprintable():
        found += [accounts.by_email(login), accounts.by_username(login)]
    if _NUMBER.fullmatch(login):
        found.append(accounts.by_number(int(login)))
    different = {account.account: account for account in found if account is not None}
    if not different:
        raise CommandFailed(
            "there is no account with this username, e-mail address or number, so nothing was "
            f"changed. {own_command('accounts list', config.named)} shows all"
        )
    if len(different) > 1:
        raise CommandFailed(
            _two([f"account {each.account} {shown(each.username)}" for each in different.values()])
        )
    [account] = different.values()
    return account


def _two(found: list[str]) -> str:
    return (
        f"this fits {' and '.join(found)}, so nothing was changed. Use the name of the one or the "
        "number of the other"
    )


# The console


def _asked(prompt: str) -> str:
    """What the owner types without seeing it."""
    try:
        with warnings.catch_warnings():
            # It is the warning that the password will be shown.
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except getpass.GetPassWarning:
        raise CommandFailed(_NO_CONSOLE) from None
    except (EOFError, KeyboardInterrupt):
        raise CommandFailed("no password was given, so nothing was changed") from None


def _has_console() -> bool:
    """Whether somebody can type here. On Windows `getpass` would wait for ever without one."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if sys.platform != "win32":
        return True
    # There `isatty` is true for NUL as well.
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong())))


def _players(players: Sequence[tuple[int, str]]) -> str:
    return ", ".join(f"player {principal} {shown(name)}" for principal, name in players)


def _row(account: Account) -> str:
    # The name last: one in Arabic or Hebrew letters turns around what follows it.
    locked = "  locked" if account.locked else ""
    return f"{account.account}{locked}  {shown(account.username)}"


def _binding(bound: tuple[str, str] | None) -> str:
    return "not bound" if bound is None else _network(bound[0])


def _network(issuer: str) -> str:
    if issuer == RPCN:
        return RPCN
    return f"issuer {_escaped(issuer)}" if issuer else "unknown network"


def shown(text: str) -> str:
    """In quotes, so that a space at the end is seen."""
    return f'"{_escaped(text)}"'


def _escaped(text: str) -> str:
    """Without what a terminal would obey or not show. Players and the makers of files choose
    their texts themselves."""

    def escape(character: str) -> str:
        if character in '"\\':
            return f"\\{character}"
        if character.isprintable() and not _INVISIBLE.match(character):
            return character
        return f"\\u{{{ord(character):x}}}"

    return "".join(map(escape, text))


def table(rows: Sequence[tuple[str, ...]]) -> list[str]:
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
