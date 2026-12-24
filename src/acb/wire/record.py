"""`Record`: a class whose fields, in order, are the layout of a message or a part of one."""

from __future__ import annotations

from typing import Any, ClassVar, Self

from acb.wire.errors import DecodeError, EncodeError, SchemaError
from acb.wire.fields import Field
from acb.wire.reader import Reader
from acb.wire.values import sized


class Record:
    """Base class for layouts.

    Declare a subclass with `Field` attributes. They are sent in the order they
    are declared, after those of the parent class.
    """

    _fields: ClassVar[tuple[Field[Any], ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        found: dict[str, Field[Any]] = {}
        for klass in reversed(cls.__mro__):
            for name, value in vars(klass).items():
                if isinstance(value, Field):
                    found[name] = value
                else:
                    found.pop(name, None)
        for name in found:
            if name.startswith("_") or name in vars(Record):
                raise SchemaError(f"{cls.__name__}.{name}: the name is taken by Record")
        cls._fields = tuple(found.values())

    def __init__(self, /, **values: Any) -> None:
        unknown = values.keys() - {field.name for field in self._fields}
        if unknown:
            names = ", ".join(sorted(unknown))
            raise TypeError(f"{type(self).__name__} has no field named {names}")
        self._values: dict[str, Any] = values

    @classmethod
    def fields(cls) -> tuple[Field[Any], ...]:
        """The fields, in wire order."""
        return cls._fields

    @classmethod
    def read(cls, reader: Reader) -> Self:
        """Take one record from the front."""
        try:
            return cls._read_fields(reader)
        except DecodeError as error:
            raise error.under(cls.__name__) from None

    @classmethod
    def decode(cls, data: bytes) -> Self:
        """Read a record that uses every byte of `data`."""
        record, rest = cls.decode_partial(data)
        if rest:
            raise DecodeError(f"{len(rest)} bytes left over", (cls.__name__,))
        return record

    @classmethod
    def decode_partial(cls, data: bytes) -> tuple[Self, bytes]:
        """Read a record from the start of `data`, and return the bytes after it too."""
        reader = Reader(data)
        record = cls.read(reader)
        return record, reader.take(reader.remaining)

    def encode(self) -> bytes:
        try:
            return self._write_fields()
        except EncodeError as error:
            raise error.under(type(self).__name__) from None

    # The two below leave the class name out of an error's path, for records inside others.

    @classmethod
    def _read_fields(cls, reader: Reader) -> Self:
        values = {}
        for field in cls._fields:
            try:
                values[field.name] = field.read(reader)
            except DecodeError as error:
                raise error.under(field.name) from None
        return cls(**values)

    def _write_fields(self) -> bytes:
        out = bytearray()
        for field in self._fields:
            try:
                out += field.write(getattr(self, field.name))
            except EncodeError as error:
                raise error.under(field.name) from None
        return bytes(out)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Record) or type(other) is not type(self):
            return NotImplemented
        return all(getattr(self, f.name) == getattr(other, f.name) for f in self._fields)

    def __repr__(self) -> str:
        """Text and bytes by their size only: a record can hold a password."""
        values = ", ".join(f"{f.name}={_shown(getattr(self, f.name))}" for f in self._fields)
        return f"{type(self).__name__}({values})"


def _shown(value: object) -> str:
    """`sized`, but for each part of a list, a map or a record inside a record."""
    if isinstance(value, Record):
        return repr(value)
    if isinstance(value, list):
        return f"[{', '.join(_shown(item) for item in value)}]"
    if isinstance(value, dict):
        return f"{{{', '.join(f'{_shown(k)}: {_shown(v)}' for k, v in value.items())}}}"
    return sized(value)
