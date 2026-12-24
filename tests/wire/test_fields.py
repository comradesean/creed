import contextlib
from datetime import UTC, datetime
from typing import Any

import pytest

from acb.wire import (
    F32,
    F64,
    I8,
    I32,
    U8,
    U16,
    U32,
    U64,
    AnyData,
    AnyValue,
    Bool,
    Buffer,
    Bytes,
    DateTime,
    DecodeError,
    EncodeError,
    Field,
    List,
    Map,
    Moment,
    Nested,
    QBuffer,
    Reader,
    Record,
    SchemaError,
    StationUrl,
    String,
    Url,
    WireError,
)

URL = "prudp:/address=192.168.1.100;port=3658;sid=15;odd=1"


class Pair(Record):
    key = U32(evidence="test")
    name = String(evidence="test")


class Nothing(Record):
    pass


def check(field: Field[Any], value: object, data: bytes) -> None:
    assert field.write(value) == data
    reader = Reader(data)
    assert field.read(reader) == value
    assert reader.remaining == 0
    assert 0 < field.min_size <= len(data)


@pytest.mark.parametrize(
    ("field", "value", "data"),
    [
        (U8, 0xFE, "fe"),
        (U16, 0x1234, "3412"),
        (U32, 1, "01000000"),
        (U64, 0x0123456789ABCDEF, "efcdab8967452301"),
        (I8, -1, "ff"),
        (I32, -2, "feffffff"),
        (Bool, True, "01"),
        (Bool, False, "00"),
        (F32, 1.5, "0000c03f"),
        (F64, 1.5, "000000000000f83f"),
        (String, "", "010000"),
        (String, "ab", "0300616200"),
        (String, "\xe9", "0200e900"),
        (Buffer, b"\x01\x02", "020000000102"),
        (QBuffer, b"\x01\x02", "02000102"),
        (DateTime, Moment(0x0102030405060708), "0807060504030201"),
        (StationUrl, Url("prudp", {"sid": "1"}), "0d0070727564703a2f7369643d3100"),
        (AnyData, AnyValue("Ab", b"\x07"), "03004162000100000007"),
    ],
)
def test_round_trip(field: type[Field[Any]], value: object, data: str) -> None:
    check(field(evidence="test"), value, bytes.fromhex(data))


def test_the_other_fields_round_trip() -> None:
    check(Bytes(3, evidence="test"), b"abc", b"abc")
    check(Nested(Pair, evidence="test"), Pair(key=1, name="a"), bytes.fromhex("0100000002006100"))
    check(List(U16, evidence="test"), [1, 2], bytes.fromhex("0200000001000200"))
    check(
        List(Pair, evidence="test"),
        [Pair(key=1, name="a")],
        bytes.fromhex("010000000100000002006100"),
    )
    check(Map(U8, U16, evidence="test"), {1: 2}, bytes.fromhex("01000000010200"))
    check(
        Map(U8, Pair, evidence="test"),
        {9: Pair(key=1, name="a")},
        bytes.fromhex("01000000090100000002006100"),
    )


def test_a_map_keeps_the_order_it_was_sent_in() -> None:
    field = Map(U8, U8, evidence="test")
    data = bytes.fromhex("0200000002aa01bb")
    assert field.write(field.read(Reader(data))) == data


def test_a_key_sent_twice_is_a_decode_error() -> None:
    with pytest.raises(DecodeError, match="twice"):
        Map(U8, U8, evidence="test").read(Reader(bytes.fromhex("0200000001aa01bb")))


@pytest.mark.parametrize("key", [Pair, StationUrl])
def test_a_key_python_cannot_hash_is_refused(key: Any) -> None:
    with pytest.raises(SchemaError, match="key"):
        Map(key, U8, evidence="test")


def test_a_field_needs_evidence() -> None:
    for evidence in ("", "  "):
        with pytest.raises(SchemaError):
            U32(evidence=evidence)
    with pytest.raises(SchemaError):
        List(U32, evidence="")


def test_elements_that_can_be_empty_are_refused() -> None:
    with pytest.raises(SchemaError):

        class Bad(Record):
            items = List(Nothing, evidence="test")

    with pytest.raises(SchemaError):
        Bytes(0, evidence="test")


@pytest.mark.parametrize("item", [Bytes, List, Map, Nested])
def test_a_field_that_needs_arguments_cannot_be_an_element(item: Any) -> None:
    with pytest.raises(SchemaError):
        List(item, evidence="test")


@pytest.mark.parametrize(
    "field", [List(U32, evidence="test"), Map(U32, U32, evidence="test")], ids=["list", "map"]
)
def test_a_huge_count_is_refused_first(field: Field[Any]) -> None:
    with pytest.raises(DecodeError, match="count is too large") as caught:
        field.read(Reader(bytes.fromhex("ffffffff")))
    # A count read from the wrong place can be part of a name.
    assert not any(part in str(caught.value) for part in ("4294967295", "17179869180"))


def test_text_outside_latin_1_is_an_encode_error() -> None:
    with pytest.raises(EncodeError, match="Latin-1"):
        String(evidence="test").write("\u20ac")


@pytest.mark.parametrize(
    ("data", "reason"), [("02006162", "zero"), ("0000", "length 0"), ("050061", "needs 5")]
)
def test_a_bad_string_is_a_decode_error(data: str, reason: str) -> None:
    with pytest.raises(DecodeError, match=reason):
        String(evidence="test").read(Reader(bytes.fromhex(data)))


@pytest.mark.parametrize("byte", [1, 2, 0xFF])
def test_any_byte_but_zero_reads_as_true(byte: int) -> None:
    field = Bool(evidence="test")
    value = field.read(Reader(bytes([byte])))
    assert value is True
    assert field.write(value) == b"\x01"


def test_any_data_has_named_parts() -> None:
    value = AnyData(evidence="test").read(Reader(bytes.fromhex("03004162000100000007")))
    assert (value.class_name, value.contents) == ("Ab", b"\x07")
    with pytest.raises(AttributeError):
        value.class_name = "x"  # type: ignore[misc]
    assert AnyData(evidence="test").new_default() == AnyValue("", b"")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (U8(evidence="t"), 256),
        (U8(evidence="t"), -1),
        (Bool(evidence="t"), 2),
        (I8(evidence="t"), 128),
        (U32(evidence="t"), "1"),
        (F32(evidence="t"), 1e300),
        (F64(evidence="t"), "1"),
        (String(evidence="t"), "a" * 0xFFFF),
        (QBuffer(evidence="t"), bytes(0x10000)),
        (Buffer(evidence="t"), "ab"),
        (Bytes(4, evidence="t"), b"abc"),
        (List(U8, evidence="t"), None),
        (Map(U8, U8, evidence="t"), None),
        (Nested(Pair, evidence="t"), Nothing()),
        (DateTime(evidence="t"), Moment(-1)),
        (StationUrl(evidence="t"), Url("prudp", {"a": "1;b=2"})),
        (AnyData(evidence="t"), None),
        (AnyData(evidence="t"), ("Ab", b"")),
    ],
)
def test_a_value_that_does_not_fit_is_an_encode_error(field: Field[Any], value: object) -> None:
    with pytest.raises(EncodeError):
        field.write(value)


@pytest.mark.parametrize("value", [None, "1", b"1", -1, 2**70, 1.5, [1], {1: 1}, object()])
def test_encoding_any_other_value_raises_nothing_else(value: Any) -> None:
    fields: list[Field[Any]] = [
        U8(evidence="t"),
        U64(evidence="t"),
        Bool(evidence="t"),
        F32(evidence="t"),
        F64(evidence="t"),
        String(evidence="t"),
        Buffer(evidence="t"),
        QBuffer(evidence="t"),
        Bytes(4, evidence="t"),
        DateTime(evidence="t"),
        StationUrl(evidence="t"),
        AnyData(evidence="t"),
        Nested(Pair, evidence="t"),
        List(U8, evidence="t"),
        Map(U8, U8, evidence="t"),
    ]
    values = [value, [value], {1: value}, Moment(value), Url("prudp", value), Url(value, {})]
    values += [AnyValue(value, b""), AnyValue("", value), Pair(key=value), Pair(name=value)]
    for field in fields:
        for wrong in values:
            with contextlib.suppress(EncodeError):
                field.write(wrong)


def test_errors_are_wire_errors() -> None:
    for error in (DecodeError, EncodeError, SchemaError):
        assert issubclass(error, WireError)


def test_a_url_keeps_its_order_and_unknown_keys() -> None:
    url = Url.parse(URL)
    assert str(url) == URL
    assert list(url.params) == ["address", "port", "sid", "odd"]
    assert (url.address, url.port, url.pid) == ("192.168.1.100", 3658, 0)
    assert Url.parse("prudps:/PID=2").pid == 2


@pytest.mark.parametrize("text", ["", "prudp", "prudp:address=1"])
def test_text_without_a_scheme_is_not_a_url(text: str) -> None:
    with pytest.raises(DecodeError):
        Url.parse(text)


@pytest.mark.parametrize(
    ("text", "params", "again"),
    [
        ("prudp:/", {}, "prudp:/"),
        ("prudp:/;a=1;;b=2;", {"a": "1", "b": "2"}, "prudp:/a=1;b=2"),
        ("prudp:/a;b=2", {"a": "", "b": "2"}, "prudp:/a=;b=2"),
        ("prudp:/a=1;b=2;a=3", {"a": "3", "b": "2"}, "prudp:/a=3;b=2"),
        ("prudp:/a=x=y", {"a": "x=y"}, "prudp:/a=x=y"),
    ],
)
def test_a_url_is_parsed_as_the_go_server_does(
    text: str, params: dict[str, str], again: str
) -> None:
    url = Url.parse(text)
    assert url.params == params
    assert list(url.params) == list(params)
    assert str(url) == again


def test_a_moment_packs_its_parts() -> None:
    packed = 2010 << 26 | 11 << 22 | 16 << 17 | 23 << 12 | 59 << 6 | 58
    when = datetime(2010, 11, 16, 23, 59, 58, tzinfo=UTC)
    assert Moment.from_datetime(when) == Moment(packed)
    assert Moment(packed).to_datetime() == when


@pytest.mark.parametrize("packed", [0, 2**64 - 1])
def test_a_moment_that_is_no_date_survives(packed: int) -> None:
    field = DateTime(evidence="test")
    data = packed.to_bytes(8, "little")
    moment = field.read(Reader(data))
    assert moment.to_datetime() is None
    assert field.write(moment) == data


def test_a_map_value_that_can_be_empty_is_refused() -> None:
    with pytest.raises(SchemaError, match="no bytes"):
        Map(U8, Nothing, evidence="test")


def test_a_meaning_must_be_one_we_know() -> None:
    with pytest.raises(SchemaError, match="certain"):
        U8(evidence="test", meaning="certain")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("3658", 3658),
        ("+5", 5),
        ("-5", -5),
        ("007", 7),
        ("", 0),
        ("1_000", 0),
        (" 5 ", 0),
        ("5\n", 0),
        ("\xb2", 0),
        ("\u0665", 0),
        ("9223372036854775808", 0),
    ],
)
def test_url_numbers_are_read_as_go_reads_them(text: str, number: int) -> None:
    url = Url("prudp", {"port": text, "PID": text})
    assert (url.port, url.pid) == (number, number)


@pytest.mark.parametrize(
    "field, data",
    [
        (Map(String, U8, evidence="test"), b"\x02\0\0\0" + b"\x04\0bob\0\x01" * 2),
        (StationUrl(evidence="test"), b"\x04\0bob\0"),
    ],
)
def test_a_decode_error_does_not_quote_what_was_received(field: Field[Any], data: bytes) -> None:
    with pytest.raises(DecodeError) as caught:
        field.read(Reader(data))
    assert "bob" not in str(caught.value)
