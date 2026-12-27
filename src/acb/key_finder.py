"""The `psn-key` command: the key that Sony signs this game's tickets with, from recordings of
the owner's own console.

The server later believes whoever made the tickets that the key fits. So a key is written only
for one issuer, and only if the tickets of that issuer are of one account, unless the owner
names the issuer. What a registration says is never shown, but counts and an issuer that is a
key's number. Any other issuer is text from the client, and might be somebody's name.
"""

import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from acb.capture import Cause, Direction, Replay, read_capture
from acb.config import Config
from acb.formats.npticket import RPCN, BadTicket, NpTicket, psn_key_file
from acb.formats.psn_key import NoKey, different, find_key, readable, store_key
from acb.messages.secure import RegisterEx
from acb.own_command import own_command
from acb.rmc import RequestEnvelope
from acb.startup import psn_keys_folder
from acb.wire import DecodeError

ERROR = "error: "
#: A key's number, as the issuer of a ticket names it: four bytes in hex.
KEY_NUMBER = re.compile(r"[0-9a-f]{8}")

_WARNING = (
    "The server will believe whoever made these tickets. Keep the key only if nobody but your own "
    "console played in the recordings."
)

Say = Callable[[str], None]


@dataclass(frozen=True)
class _Registration:
    ticket: NpTicket
    address: str  # the client's IP address, which is only counted


def find_psn_key(config: Config, recordings: Sequence[Path], issuer: str | None, say: Say) -> bool:
    """Writes the key of the tickets in the recordings, and says what it does. `issuer`, a key's
    number, is the one to take; `None` takes the only one there is. Whether the key is in place
    afterwards."""
    folder = psn_keys_folder(config)
    assert folder is not None  # settings from a file, and the defaults, always have one
    by_issuer: defaultdict[str, list[_Registration]] = defaultdict(list)
    for registration in _registrations(config, recordings, say):
        by_issuer[registration.ticket.issuer].append(registration)
    if not by_issuer:
        say(
            f"{ERROR}no ticket of Sony's PSN was found. It takes a real PS3 that is signed in to "
            "PSN, and two starts of the game with traffic_log = true"
        )
        return False
    keys = {each: _examine(each, found, say) for each, found in by_issuer.items()}
    if issuer is None:
        if len(by_issuer) > 1:
            say(
                f"{ERROR}the recordings hold tickets of {len(by_issuer)} issuers, so nothing was "
                "written. Only your own console should have played. If you know which issuer is "
                "yours, name it with --issuer"
            )
            return False
        [issuer] = by_issuer
        accounts = _accounts(by_issuer[issuer])
        if accounts > 1 and keys[issuer] is not None:
            say(
                f"{ERROR}the tickets are of {accounts} accounts, so nothing was written: only "
                "your own console should have played. If you know that the issuer is yours, name "
                "it with --issuer"
            )
            return False
    elif issuer not in by_issuer:
        say(f"{ERROR}no ticket of issuer {issuer} was found, so nothing was written")
        return False
    key = keys[issuer]
    if key is None:
        say(f"{ERROR}no key was written")
        return False
    say(_WARNING)
    try:
        new = store_key(psn_key_file(folder, issuer), key)
    except NoKey as error:
        say(f"{ERROR}{error}")
        return False
    except OSError as error:
        say(f"{ERROR}{psn_key_file(folder, issuer)} was not written: {error.strerror}")
        return False
    if new:
        say(f"the key is now in {psn_key_file(folder, issuer)}")
        command = own_command("check", config.named)
        say(f"Next: restart the server. {command} says whether it can start.")
    else:
        say(f"the key is already there: {psn_key_file(folder, issuer)}")
    return True


def _examine(issuer: str, found: list[_Registration], say: Say) -> tuple[int, int] | None:
    """Says what the tickets of one issuer are, and returns their key if they have one."""
    tickets = [each.ticket for each in found]
    usable = [ticket for ticket in tickets if readable(ticket)]
    count = len(different(usable))
    name = f"issuer {issuer}" if KEY_NUMBER.fullmatch(issuer) else _hidden(issuer)
    say(
        f"{name}: {_count(len(tickets), 'registration')}, {_count(count, 'different ticket')}, "
        f"{_count(_accounts(found), 'account')}, "
        f"{_count(len({each.address for each in found}), 'address', 'addresses')}"
    )
    if unreadable := len(tickets) - len(usable):
        say(f"  {unreadable} without a readable signature, left out")
    if not KEY_NUMBER.fullmatch(issuer):
        say("  this issuer cannot be the number of a key, which has four bytes: no key for it")
        return None
    if count < 2:
        say(
            "  two different tickets with a readable signature are needed: start the game once "
            "more with traffic_log = true, and give both recordings"
        )
        return None
    key = find_key(usable)
    if key is None:
        say(
            "  these tickets are not signed as expected: no one key signed them all. First "
            "record two more starts of the game and try those alone. If the same is said again, "
            "Sony signs them in another way"
        )
        return None
    say("  one key signed them all")
    return key


def _hidden(issuer: str) -> str:
    # The text may be a name, so only its length is told.
    return f"an issuer of {_count(len(issuer), 'character')}"


def _accounts(found: list[_Registration]) -> int:
    return len({each.ticket.account_id for each in found})


def _registrations(config: Config, recordings: Sequence[Path], say: Say) -> list[_Registration]:
    """The registrations with a ticket of Sony's for the game. It says how many there were, and
    why the others do not count. What cannot be read of a recording goes to standard error."""
    kept = []
    found: Counter[str] = Counter()
    opened = unread = 0
    for path in recordings:
        try:
            capture = read_capture(path)
        except OSError as error:
            print(f"{path}: {error.strerror}", file=sys.stderr)
            continue
        opened += 1
        if capture.problem:
            print(capture.problem, file=sys.stderr)
        replay = Replay(capture.records)
        for call in replay:
            request = call.envelope
            if (
                call.direction != Direction.INBOUND
                or not isinstance(request, RequestEnvelope)
                or (request.protocol, request.method) != (RegisterEx.protocol, RegisterEx.method)
            ):
                continue
            try:
                login = RegisterEx.decode(request.body).login_data
                if login.class_name != "SonyNPTicket":
                    found["without a PSN ticket"] += 1
                    continue
                ticket = NpTicket.from_login_data(login.contents)
            except (DecodeError, BadTicket):
                found["that cannot be read"] += 1
                continue
            if ticket.issuer == RPCN:
                found["with a ticket of RPCN, skipped: its key is known"] += 1
            elif not ticket.issuer:
                found["with a ticket that nobody signed"] += 1
            elif ticket.service_id not in config.titles:
                found["for a title that is not in server.titles, skipped"] += 1
            else:
                found["with a ticket of another issuer"] += 1
                kept.append(_Registration(ticket, call.peer.rpartition(":")[0]))
        unread += sum(problem.cause != Cause.BAD_CHECKSUM for problem in replay.problems)
    say(f"{_count(opened, 'recording')} with {_count(found.total(), 'registration')}")
    for what, times in found.items():
        say(f"  {times} {what}")
    if unread:
        say(f"  {_count(unread, 'other piece')} of traffic could not be read")
    return kept


def _count(number: int, what: str, plural: str = "") -> str:
    return f"{number} {what}" if number == 1 else f"{number} {plural or what + 's'}"
