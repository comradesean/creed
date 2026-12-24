"""The values that some fields hold, where Python has no type of its own for them."""

from __future__ import annotations

import re
from collections.abc import Sized
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Self

from acb.wire.errors import DecodeError


def sized(value: object) -> str:
    """How a repr or an error shows a value: a number as it is, anything else by type and size.

    Text and bytes can hold a password, a ticket or an address, and both end up in logs.
    """
    if value is None or isinstance(value, int | float | AnyValue | Moment | Url):
        return repr(value)  # the last three keep to this rule themselves
    kind = type(value).__name__
    return f"<{kind} of {len(value)}>" if isinstance(value, Sized) else f"<{kind}>"


@dataclass(frozen=True)
class Moment:
    """A Quazal DateTime: calendar fields packed into 64 bits, with no time zone.

    From the low end: second 6 bits, minute 6, hour 5, day 5, month 4, then the year.
    """

    packed: int

    def __repr__(self) -> str:
        return f"Moment(packed={sized(self.packed)})"

    @classmethod
    def from_datetime(cls, when: datetime) -> Self:
        """Pack the fields as they read; microseconds and time zone are dropped."""
        return cls(
            when.year << 26
            | when.month << 22
            | when.day << 17
            | when.hour << 12
            | when.minute << 6
            | when.second
        )

    def to_datetime(self) -> datetime | None:
        """The date, marked as UTC; `None` if the fields are no date, as in an unset one."""
        packed = self.packed
        try:
            return datetime(
                packed >> 26,
                packed >> 22 & 0xF,
                packed >> 17 & 0x1F,
                packed >> 12 & 0x1F,
                packed >> 6 & 0x3F,
                packed & 0x3F,
                tzinfo=UTC,
            )
        except (ValueError, OverflowError):
            return None


@dataclass
class Url:
    """A station URL, such as `prudp:/address=192.168.1.100;port=3658;sid=15`.

    `params` keeps the order of the keys, and unknown keys, so a peer's URL can be passed on.
    """

    scheme: str
    params: dict[str, str]

    @classmethod
    def parse(cls, text: str) -> Self:
        """Parse as leniently as the Go server: only text without `:/` is refused.

        Empty parts are skipped, a part without `=` is a key with an empty value, and a
        repeated key keeps its first position and takes its last value.
        """
        scheme, separator, rest = text.partition(":/")
        if not separator:
            raise DecodeError("not a station URL")  # the text may hold an address
        pairs = [part.partition("=") for part in rest.split(";") if part]
        return cls(scheme, {key: value for key, _, value in pairs})

    def __repr__(self) -> str:
        return f"Url(scheme={sized(self.scheme)}, params={sized(self.params)})"

    def __str__(self) -> str:
        return f"{self.scheme}:/" + ";".join(f"{k}={v}" for k, v in self.params.items())

    @property
    def address(self) -> str:
        return self.params.get("address", "")

    @property
    def port(self) -> int:
        return self._number("port")

    @property
    def pid(self) -> int:
        return self._number("PID")

    def _number(self, key: str) -> int:
        """What Go's `Atoi` reads: a sign and ASCII digits within 64 bits, or else 0."""
        text = self.params.get(key, "")
        if not re.fullmatch(r"[+-]?[0-9]+", text):
            return 0
        try:
            number = int(text)
        except ValueError:  # more digits than Python converts
            return 0
        return number if -(2**63) <= number < 2**63 else 0


@dataclass(frozen=True)
class AnyValue:
    """What an `AnyData` field holds: a class name and the encoded contents of that class."""

    class_name: str
    contents: bytes

    def __repr__(self) -> str:
        return f"AnyValue(class_name={sized(self.class_name)}, contents={sized(self.contents)})"
