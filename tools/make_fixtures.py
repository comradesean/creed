"""Make tests/fixtures/calls.json: one captured request of each call and size, made anonymous.

    python tools/make_fixtures.py [captures]      (default: ACB_CAPTURES, else ref/captures)

Captures are private, and git is forever. So every field of every record has a rule in `RULES`
that says what becomes of it, and a field without one stops the script. A rule keeps only what
the protocol defines: identifiers of attributes, statistics, news types and boards, counts,
enums and flags. Everything else is invented from the length of the value and its place in the
message, so that the size stays and the same captures give the same file.
"""

import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from acb.builds import v1_00
from acb.capture import Replay, read_capture
from acb.messages import (
    authentication,
    contacts,
    game_info,
    game_session,
    localization,
    nat_traversal,
    news,
    persistent_store,
    player_stats,
    privileges,
    secure,
    single_player_stats,
    sony_np,
    tracking_ext,
    ubi_account,
    ubi_news,
    uplay_win,
)
from acb.messages.common import (
    ResultRange,
    SessionAttribute,
    SessionKey,
    SessionProperty,
    StatValue,
)
from acb.rmc import RequestEnvelope
from acb.wire import AnyValue, List, Nested, Record, Url

ROOT = Path(__file__).parents[1]
OUTPUT = ROOT / "tests" / "fixtures" / "calls.json"


class NoRule(Exception):
    """Something the rules say nothing about. Its text holds no captured value."""


#: A rule takes the captured value and a counter of the values invented so far in the message.
Rule = Callable[[Any, Counter[str]], Any]


def _next(counter: Counter[str], kind: str) -> int:
    counter[kind] += 1
    return counter[kind]


def keep(value: Any, counter: Counter[str]) -> Any:
    """For what the protocol defines."""
    return value


def constant(invented: Any) -> Rule:
    return lambda value, counter: invented


def one_of(*allowed: Any) -> Rule:
    """A name or number of the protocol, which anything else is not."""

    def rule(value: Any, counter: Counter[str]) -> Any:
        if value not in allowed:
            raise NoRule("a value that is not one of the protocol's known ones")
        return value

    return rule


def numbered(kind: str, base: int) -> Rule:
    """A principal or the number of a session, gathering or news item; 0 stays nobody."""
    return lambda value, counter: base + _next(counter, kind) if value else 0


def small(value: int, counter: Counter[str]) -> int:
    """A statistic."""
    return _next(counter, "statistic") % 100


def text(label: str) -> Rule:
    """Text of the same length, such as `player01` or `file01xxxx`."""

    def rule(value: str, counter: Counter[str]) -> str:
        invented = f"{label}{_next(counter, label):02}"
        return invented.ljust(len(value), "x")[: len(value)]

    return rule


def digits(value: str, counter: Counter[str]) -> str:
    """A number as text, of the same length."""
    if not value:
        return value
    return f"9{_next(counter, 'digits'):0{len(value) - 1}}"[: len(value)]


def culture(value: str, counter: Counter[str]) -> str:
    """A culture code of the form xx-XX, which tells the player's language and country."""
    if len(value) != 5 or value[2] != "-":
        raise NoRule("a culture code of another form")
    return "xx-XX"


def blob(value: bytes, counter: Counter[str]) -> bytes:
    return (b"fixture." * (len(value) // 8 + 1))[: len(value)]


def _address(length: int, host: int) -> str:
    """An address of the documentation range, padded with zeros to the captured length."""
    octets = ["192", "0", "2", str(host)]
    for place in (3, 2, 1):
        missing = length - len(".".join(octets))
        octets[place] = octets[place].zfill(min(3, len(octets[place]) + max(0, missing)))
    address = ".".join(octets)
    if len(address) != length:
        raise NoRule(f"an address of {length} characters")
    return address


#: Station URL parameters that say where someone is, or who.
_URL_NUMBERS = ("port", "PID", "CID", "RVCID")
#: Those that the protocol defines: the stream, its type and the flags of the address.
_URL_PROTOCOL = ("sid", "stream", "type")


def url(value: Url, counter: Counter[str]) -> Url:
    if value.scheme not in ("prudp", "prudps"):
        raise NoRule("a URL of another scheme")
    number = _next(counter, "url")
    params = {}
    for key, old in value.params.items():
        if key == "address":
            params[key] = _address(len(old), number)
        elif key in _URL_NUMBERS:
            params[key] = digits(old, counter)
        elif key in _URL_PROTOCOL and len(old) <= 2 and old.isdigit():
            params[key] = old
        else:
            raise NoRule(f"the URL parameter {key!r}" if key.isalnum() else "a URL parameter")
    return Url(value.scheme, params)


def ticket(value: AnyValue, counter: Counter[str]) -> AnyValue:
    if value.class_name != "SonyNPTicket":
        raise NoRule("login data of another class")
    return AnyValue(value.class_name, blob(value.contents, counter))


principal = numbered("principal", 900_000)
session = numbered("session", 800_000)
gathering = numbered("gathering", 700_000)
news_item = numbered("news", 600_000)

# Session attributes. Kept: slot counts, flags, the constant 1 and the game's own enums.
_KEPT_ATTRIBUTES = {
    SessionAttribute.MAX_PUBLIC_SLOTS,
    SessionAttribute.MAX_PRIVATE_SLOTS,
    SessionAttribute.CURRENT_PUBLIC_SLOTS,
    SessionAttribute.CURRENT_PRIVATE_SLOTS,
    SessionAttribute.IS_PRIVATE,
    SessionAttribute.FREE_PUBLIC_SLOTS,
    SessionAttribute.FREE_PRIVATE_SLOTS,
    SessionAttribute.CONSTANT_ONE,
    SessionAttribute.GAME_MODE,
    SessionAttribute.REQUIRED_FREE_SLOTS,
    SessionAttribute.SESSION_TYPE,
    SessionAttribute.SESSION_FLAGS,
}
# What tells of the player: level, language, country, and what the client chose itself.
_REPLACED_ATTRIBUTES = {
    SessionAttribute.OPAQUE_CALLER_VALUE: 1,
    SessionAttribute.MAP: 1,
    SessionAttribute.LEVEL_BAND: 0,
    SessionAttribute.LANGUAGE: 1,
    SessionAttribute.COUNTRY_INDEX: 0,
    SessionAttribute.LEVEL_BAND_MINIMUM: 0,
    SessionAttribute.LEVEL_BAND_MAXIMUM: 6,
    SessionAttribute.OPAQUE_CALLER_VALUE_2: 0,
}


def _property(record: SessionProperty) -> SessionProperty:
    if record.id in _KEPT_ATTRIBUTES:
        return SessionProperty(id=record.id, value=record.value)
    invented = {int(key): value for key, value in _REPLACED_ATTRIBUTES.items()}.get(record.id)
    if invented is None:
        raise NoRule("SessionProperty: an attribute without a rule")
    return SessionProperty(id=record.id, value=invented)


#: A rule for every field of every record. A field that is a record, or a list of records, has
#: none: those records have their own. A list of plain values takes the rule for each.
RULES: dict[type[Record], dict[str, Rule]] = {
    # Shared records.
    SessionKey: {"type_id": one_of(1), "session_id": session},
    ResultRange: {"offset": keep, "size": keep},
    StatValue: {
        "int32": small,
        "int64": constant(0),  # leftover stack bytes of the console
        "double_bits": constant(0),
        "string": text("text"),
        "type_tag": keep,
    },
    # Requests, and the records of one protocol.
    authentication.Login: {"username": text("player")},
    authentication.RequestTicket: {"source_principal": principal, "target_principal": principal},
    secure.RegisterEx: {"urls": url, "login_data": ticket},
    persistent_store.GetItem: {"always_zero": one_of(0), "name": text("file")},
    ubi_account.GetAccount: {},
    privileges.GetPrivileges: {"locale_code": culture},
    localization.SetLocaleCode: {"locale_code": culture},
    tracking_ext.GetTagConfiguration: {"pid": digits},
    game_info.GetFileListOnGameStorage: {
        "min_elements": keep,
        "max_elements": keep,
        "name": text("file"),
    },
    nat_traversal.RequestProbeInitiation: {"target_urls": url},
    nat_traversal.InitiateProbe: {"url": url},
    game_session.CreateSession: {"type_id": one_of(1)},
    game_session.UpdateSession: {},
    game_session.MigrateSession: {},
    game_session.LeaveSession: {},
    game_session.SearchSessions: {"type_id": one_of(1), "query_mode": one_of(1, 2, 3, 4)},
    game_session.AddParticipants: {
        "public_participants": principal,
        "private_participants": principal,
    },
    game_session.RemoveParticipants: {"participants": principal},
    game_session.RegisterUrls: {"urls": url},
    game_session.AbandonSession: {},
    contacts.RetrieveGameSessionFromContact: {"session_type": one_of(1), "names": text("player")},
    sony_np.LookupSceNpIds: {"pids": principal},
    news.GetChannelsByTypes: {"types": one_of("Maintenance")},
    news.NewsRecipient: {"id": gathering, "recipient_type": keep},
    news.GetNewsHeaders: {},
    news.GetNewsMessages: {"ids": news_item},
    news.GetNumberOfNews: {},
    ubi_news.GetNewsChannel: {},
    single_player_stats.SpStatistic: {
        "property_id": keep,
        "value_int": small,
        "value_string": text("text"),
        "value_float": constant(1.0),
        "type_value": keep,
        "write_policy": keep,
    },
    single_player_stats.WritePlayerStats: {"board_id": keep, "pid": principal},
    player_stats.SubmittedPart: {"part": keep, "write_policy": keep},
    player_stats.SubmittedStatistic: {"statistic": keep},
    player_stats.SendPlayerStats: {},
    player_stats.StatQuery: {"statistic": keep, "parts": keep},
    player_stats.ReadPlayerStats: {"players": text("player")},
    player_stats.LeaderboardBoard: {"statistic": keep, "part": keep},
    player_stats.ReadLeaderboardByRange: {
        "first_rank": constant(1),  # where the player stands
        "count": keep,
        "unknown_a": constant(0),
        "unknown_b": constant(0),
    },
    player_stats.ReadLeaderboardForPlayer: {
        "player_name": text("player"),
        "count": keep,
        "unknown_a": constant(0),
        "unknown_b": constant(0),
    },
    uplay_win.GetRewards: {
        "offset": keep,
        "count": keep,
        "sort_expression": one_of("Code"),
        "culture_name": culture,
    },
}


def _invent(record: Record, counter: Counter[str]) -> Record:
    if isinstance(record, SessionProperty):
        return _property(record)
    kind = type(record)
    if kind not in RULES:
        raise NoRule(f"{kind.__name__} has no rules")
    values: dict[str, Any] = {}
    for field in kind.fields():
        value = getattr(record, field.name)
        if isinstance(field, Nested):
            values[field.name] = _invent(value, counter)
        elif isinstance(field, List) and isinstance(field.item, Nested):
            values[field.name] = [_invent(item, counter) for item in value]
        else:
            rule = RULES[kind].get(field.name)
            if rule is None:
                raise NoRule(f"{kind.__name__}.{field.name} has no rule")
            if isinstance(field, List):
                values[field.name] = [rule(item, counter) for item in value]
            else:
                values[field.name] = rule(value, counter)
    return kind(**values)


def invent(record: Record) -> Record:
    """`record` with every value that comes from a player or a session replaced."""
    return _invent(record, Counter())


def make(captures: Path) -> list[dict[str, Any]]:
    """One entry for each call and body size, from the first captured request of that size."""
    entries: dict[tuple[int, int, int], dict[str, Any]] = {}
    for path in sorted(captures.glob("*.acbcap")):
        for call in Replay(read_capture(path).records):
            envelope = call.envelope
            if not isinstance(envelope, RequestEnvelope):
                continue
            key = (envelope.protocol, envelope.method, len(envelope.body))
            if key in entries:
                continue
            request = v1_00.BUILD.calls.find(envelope.protocol, envelope.method)
            where = f"protocol {key[0]} method {key[1]}, {key[2]} bytes"
            if request is None:
                raise NoRule(f"{where}: no class")
            try:
                body = invent(request.decode(envelope.body)).encode()
            except NoRule as error:
                raise NoRule(f"{where}: {error}") from None
            except Exception as error:  # noqa: BLE001 - its text may quote the body
                raise NoRule(f"{where}: {type(error).__name__}") from None
            if len(body) != key[2]:
                raise NoRule(f"{where}: the invented body has {len(body)} bytes")
            entries[key] = {
                "call": request.__name__,
                "protocol": key[0],
                "method": key[1],
                "size": key[2],
                "body": body.hex(),
            }
    return [entries[key] for key in sorted(entries)]


def main() -> None:
    default = os.environ.get("ACB_CAPTURES") or ROOT / "ref" / "captures"
    captures = Path(sys.argv[1] if len(sys.argv) > 1 else default)
    entries = make(captures)
    if not entries:
        sys.exit("no captured requests: name the folder, or set ACB_CAPTURES")
    lines = ",\n".join(json.dumps(entry) for entry in entries)
    OUTPUT.write_text(f"[\n{lines}\n]\n", encoding="utf-8", newline="\n")
    calls = len({(entry["protocol"], entry["method"]) for entry in entries})
    size = sum(entry["size"] for entry in entries)
    print(f"{len(entries)} fixtures of {calls} calls, {size} bytes of bodies")


if __name__ == "__main__":
    main()
