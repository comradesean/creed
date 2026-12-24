"""Field descriptors: how one value of a message is coded. Everything is little endian."""

from __future__ import annotations

import struct
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Self, overload

from acb.wire.errors import DecodeError, EncodeError, SchemaError
from acb.wire.reader import Reader

if TYPE_CHECKING:
    from acb.wire.record import Record

Meaning = Literal["confirmed", "hypothesis", "unknown"]


class Field[T](ABC):
    """One value in a layout.

    Read on the class it is the field itself; read on a record it is the value.
    """

    name: str
    #: No value of this field takes fewer bytes than this.
    min_size: int

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        if not evidence.strip():
            raise SchemaError("evidence is empty")
        self.evidence = evidence
        self.meaning: Meaning = meaning

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    @overload
    def __get__(self, record: None, owner: type[Record]) -> Self: ...
    @overload
    def __get__(self, record: Record, owner: type[Record]) -> T: ...
    def __get__(self, record: Record | None, owner: type[Record]) -> Self | T:
        if record is None:
            return self
        if self.name not in record._values:
            record._values[self.name] = self.new_default()
        value: T = record._values[self.name]
        return value

    def __set__(self, record: Record, value: T) -> None:
        record._values[self.name] = value

    @abstractmethod
    def new_default(self) -> T:
        """The value of an unset field, never shared if it can be changed in place."""

    @abstractmethod
    def read(self, reader: Reader) -> T:
        """Take one value from the front, or raise `DecodeError`."""

    @abstractmethod
    def write(self, value: T) -> bytes:
        """Encode one value, or raise `EncodeError`."""


def _pack_int(value: object, size: int, *, signed: bool = False) -> bytes:
    if not isinstance(value, int):
        raise EncodeError(f"{value!r} is not an integer")
    try:
        return value.to_bytes(size, "little", signed=signed)
    except OverflowError:
        kind = "signed" if signed else "unsigned"
        raise EncodeError(f"{value} does not fit in {size} {kind} bytes") from None


def _read_uint(reader: Reader, size: int) -> int:
    return int.from_bytes(reader.take(size), "little")


class _Integer(Field[int]):
    signed: ClassVar[bool] = False
    width: ClassVar[int]

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.min_size = self.width

    def new_default(self) -> int:
        return 0

    def read(self, reader: Reader) -> int:
        return int.from_bytes(reader.take(self.width), "little", signed=self.signed)

    def write(self, value: int) -> bytes:
        return _pack_int(value, self.width, signed=self.signed)


class U8(_Integer):
    width = 1


class I8(_Integer):
    width = 1
    signed = True


class U16(_Integer):
    width = 2


class U32(_Integer):
    width = 4


class I32(_Integer):
    width = 4
    signed = True


class U64(_Integer):
    width = 8


class Bool(Field[bool]):
    """One byte: written as 0 or 1, and any byte but 0 reads as true."""

    min_size = 1

    def new_default(self) -> bool:
        return False

    def read(self, reader: Reader) -> bool:
        return reader.take(1) != b"\0"

    def write(self, value: bool) -> bytes:
        if value not in (False, True):
            raise EncodeError(f"{value!r} is not a boolean")
        return b"\x01" if value else b"\x00"


class _Float(Field[float]):
    format: ClassVar[str]

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.min_size = struct.calcsize(self.format)

    def new_default(self) -> float:
        return 0.0

    def read(self, reader: Reader) -> float:
        value: float = struct.unpack(self.format, reader.take(self.min_size))[0]
        return value

    def write(self, value: float) -> bytes:
        try:
            return struct.pack(self.format, value)
        except (struct.error, OverflowError):
            raise EncodeError(f"{value!r} is not a {self.min_size} byte float") from None


class F32(_Float):
    format = "<f"


class F64(_Float):
    format = "<d"


class String(Field[str]):
    """Latin-1 text: a u16 length that counts the closing zero, the text, the zero."""

    min_size = 3

    def new_default(self) -> str:
        return ""

    def read(self, reader: Reader) -> str:
        length = _read_uint(reader, 2)
        if length == 0:
            raise DecodeError("string has length 0")  # even empty text has its zero
        block = reader.take(length)
        if block[-1] != 0:
            raise DecodeError("string does not end in a zero")
        return block[:-1].decode("latin-1")

    def write(self, value: str) -> bytes:
        if not isinstance(value, str):
            raise EncodeError(f"{value!r} is not text")
        try:
            block = value.encode("latin-1") + b"\0"
        except UnicodeEncodeError:
            raise EncodeError(f"{value!r} is not Latin-1 text") from None
        return _pack_int(len(block), 2) + block


class _Prefixed(Field[bytes]):
    """Bytes behind their length."""

    prefix: ClassVar[int]

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.min_size = self.prefix

    def new_default(self) -> bytes:
        return b""

    def read(self, reader: Reader) -> bytes:
        return reader.take(_read_uint(reader, self.prefix))

    def write(self, value: bytes) -> bytes:
        if not isinstance(value, bytes):
            raise EncodeError(f"{value!r} is not bytes")
        return _pack_int(len(value), self.prefix) + value


class Buffer(_Prefixed):
    prefix = 4


class QBuffer(_Prefixed):
    prefix = 2


class Bytes(Field[bytes]):
    """A block of a fixed size."""

    def __init__(self, size: int, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        if size < 1:
            raise SchemaError(f"a block of {size} bytes")
        self.min_size = size

    def new_default(self) -> bytes:
        return bytes(self.min_size)

    def read(self, reader: Reader) -> bytes:
        return reader.take(self.min_size)

    def write(self, value: bytes) -> bytes:
        if not isinstance(value, bytes) or len(value) != self.min_size:
            raise EncodeError(f"{value!r} is not {self.min_size} bytes")
        return value


@dataclass(frozen=True)
class Moment:
    """A Quazal DateTime: calendar fields packed into 64 bits, with no time zone.

    From the low end: second 6 bits, minute 6, hour 5, day 5, month 4, then the year.
    """

    packed: int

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


class DateTime(Field[Moment]):
    min_size = 8

    def new_default(self) -> Moment:
        return Moment(0)

    def read(self, reader: Reader) -> Moment:
        return Moment(_read_uint(reader, 8))

    def write(self, value: Moment) -> bytes:
        if not isinstance(value, Moment):
            raise EncodeError(f"{value!r} is not a Moment")
        return _pack_int(value.packed, 8)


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
            raise DecodeError(f"{text!r} is not a station URL")
        pairs = [part.partition("=") for part in rest.split(";") if part]
        return cls(scheme, {key: value for key, _, value in pairs})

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
        """0 if the key is absent or not a number."""
        try:
            return int(self.params.get(key, ""))
        except ValueError:
            return 0


class StationUrl(Field[Url]):
    """A `Url` sent as a string."""

    min_size = String.min_size

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self._text = String(evidence=evidence, meaning=meaning)

    def new_default(self) -> Url:
        return Url("prudp", {})

    def read(self, reader: Reader) -> Url:
        return Url.parse(self._text.read(reader))

    def write(self, value: Url) -> bytes:
        if not isinstance(value, Url):
            raise EncodeError(f"{value!r} is not a Url")
        text = str(value)
        if Url.parse(text) != value:  # a separator inside a key or a value
            raise EncodeError(f"{value!r} would be read back differently")
        return self._text.write(text)


@dataclass(frozen=True)
class AnyValue:
    """What an `AnyData` field holds: a class name and the encoded contents of that class."""

    class_name: str
    contents: bytes


class AnyData(Field[AnyValue]):
    """An `AnyValue`: the name as a string, then the contents as a buffer."""

    min_size = String.min_size + Buffer.prefix

    def __init__(self, *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self._name = String(evidence=evidence, meaning=meaning)
        self._data = Buffer(evidence=evidence, meaning=meaning)

    def new_default(self) -> AnyValue:
        return AnyValue("", b"")

    def read(self, reader: Reader) -> AnyValue:
        return AnyValue(self._name.read(reader), self._data.read(reader))

    def write(self, value: AnyValue) -> bytes:
        if not isinstance(value, AnyValue):
            raise EncodeError(f"{value!r} is not an AnyValue")
        return self._name.write(value.class_name) + self._data.write(value.contents)


class Nested[R: Record](Field[R]):
    """A record inside another."""

    def __init__(self, record: type[R], *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.record = record
        self.min_size = sum(field.min_size for field in record.fields())

    def new_default(self) -> R:
        return self.record()

    def read(self, reader: Reader) -> R:
        return self.record._read_fields(reader)

    def write(self, value: R) -> bytes:
        # A subclass has more fields, which the other side would not expect.
        if type(value) is not self.record:
            raise EncodeError(f"{value!r} is not a {self.record.__name__}")
        return value._write_fields()


def _element(item: type[Any], evidence: str, meaning: Meaning) -> Field[Any]:
    """The field for one element of a list or map, which shares its container's evidence."""
    if not issubclass(item, Field):
        return Nested(item, evidence=evidence, meaning=meaning)
    if issubclass(item, Bytes | Nested | List | Map):
        raise SchemaError(f"a bare {item.__name__} does not say what it holds")
    return item(evidence=evidence, meaning=meaning)


def _read_count(reader: Reader, element_size: int) -> int:
    """A u32 count, refused before anything is built if the bytes cannot hold it."""
    count = _read_uint(reader, 4)
    if count * element_size > reader.remaining:
        raise DecodeError(
            f"count {count} needs at least {count * element_size} bytes, {reader.remaining} left"
        )
    return count


class List[E](Field[list[E]]):
    """A u32 count, then the elements."""

    min_size = 4

    @overload
    def __init__(
        self, item: type[Field[E]], *, evidence: str, meaning: Meaning = "confirmed"
    ) -> None: ...
    @overload
    def __init__[R: Record](
        self: List[R], item: type[R], *, evidence: str, meaning: Meaning = "confirmed"
    ) -> None: ...
    def __init__(self, item: type[Any], *, evidence: str, meaning: Meaning = "confirmed") -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.item: Field[E] = _element(item, evidence, meaning)
        if self.item.min_size < 1:
            raise SchemaError(f"a list of {item.__name__}, which can take no bytes")

    def new_default(self) -> list[E]:
        return []

    def read(self, reader: Reader) -> list[E]:
        items: list[E] = []
        for index in range(_read_count(reader, self.item.min_size)):
            try:
                items.append(self.item.read(reader))
            except DecodeError as error:
                raise error.under(f"[{index}]") from None
        return items

    def write(self, value: list[E]) -> bytes:
        if not isinstance(value, list):
            raise EncodeError(f"{value!r} is not a list")
        out = bytearray(_pack_int(len(value), 4))
        for index, item in enumerate(value):
            try:
                out += self.item.write(item)
            except EncodeError as error:
                raise error.under(f"[{index}]") from None
        return bytes(out)


class Map[K, V](Field[dict[K, V]]):
    """A u32 count, then each key with its value, in the order of the `dict`."""

    min_size = 4

    @overload
    def __init__(
        self,
        key: type[Field[K]],
        value: type[Field[V]],
        *,
        evidence: str,
        meaning: Meaning = "confirmed",
    ) -> None: ...
    @overload
    def __init__[R: Record](
        self: Map[K, R],
        key: type[Field[K]],
        value: type[R],
        *,
        evidence: str,
        meaning: Meaning = "confirmed",
    ) -> None: ...
    def __init__(
        self,
        key: type[Any],
        value: type[Any],
        *,
        evidence: str,
        meaning: Meaning = "confirmed",
    ) -> None:
        super().__init__(evidence=evidence, meaning=meaning)
        self.key: Field[K] = _element(key, evidence, meaning)
        self.value: Field[V] = _element(value, evidence, meaning)
        if type(self.key.new_default()).__hash__ is None:
            raise SchemaError(f"{key.__name__} cannot be a map key: it cannot be hashed")
        if self.key.min_size + self.value.min_size < 1:
            raise SchemaError("a map whose entries can take no bytes")

    def new_default(self) -> dict[K, V]:
        return {}

    def read(self, reader: Reader) -> dict[K, V]:
        entries: dict[K, V] = {}
        for index in range(_read_count(reader, self.key.min_size + self.value.min_size)):
            try:
                key = _read_part(self.key, reader, "key")
                if key in entries:
                    raise DecodeError(f"key {key!r} is sent twice")
                entries[key] = _read_part(self.value, reader, "value")
            except DecodeError as error:
                raise error.under(f"[{index}]") from None
        return entries

    def write(self, value: dict[K, V]) -> bytes:
        if not isinstance(value, dict):
            raise EncodeError(f"{value!r} is not a dict")
        out = bytearray(_pack_int(len(value), 4))
        for index, (key, item) in enumerate(value.items()):
            try:
                out += _write_part(self.key, key, "key")
                out += _write_part(self.value, item, "value")
            except EncodeError as error:
                raise error.under(f"[{index}]") from None
        return bytes(out)


def _read_part[T](field: Field[T], reader: Reader, step: str) -> T:
    try:
        return field.read(reader)
    except DecodeError as error:
        raise error.under(step) from None


def _write_part[T](field: Field[T], value: T, step: str) -> bytes:
    try:
        return field.write(value)
    except EncodeError as error:
        raise error.under(step) from None
