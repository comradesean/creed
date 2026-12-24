import pytest

from acb.wire import (
    U8,
    U32,
    Bool,
    DecodeError,
    EncodeError,
    List,
    Map,
    Nested,
    Reader,
    Record,
    SchemaError,
    StationUrl,
    String,
    Url,
)


class Privilege(Record):
    key = U32(evidence="test", meaning="hypothesis")
    name = String(evidence="test")


class Longer(Privilege):
    extra = U8(evidence="test")


class Reply(Record):
    results = List(Privilege, evidence="test")


class Holder(Record):
    items = List(U32, evidence="test")
    table = Map(U8, U8, evidence="test")
    one = Nested(Privilege, evidence="test")
    url = StationUrl(evidence="test")


def test_a_record_round_trips() -> None:
    data = bytes.fromhex("0100000002006100")
    record = Privilege(key=1, name="a")
    assert record.encode() == data
    assert Privilege.decode(data) == record
    assert Privilege.read(Reader(data)) == record


def test_fields_keep_declaration_order() -> None:
    assert [field.name for field in Privilege.fields()] == ["key", "name"]
    assert [field.name for field in Longer.fields()] == ["key", "name", "extra"]
    assert Longer(key=1, name="", extra=2).encode() == bytes.fromhex("0100000001000002")


def test_a_field_on_the_class_is_the_field() -> None:
    assert Privilege.key.meaning == "hypothesis"
    assert Privilege.key.evidence == "test"
    assert Privilege.name.meaning == "confirmed"


def test_unset_fields_have_defaults() -> None:
    record = Holder()
    assert (record.items, record.table, record.one) == ([], {}, Privilege(key=0, name=""))
    assert record.url == Url("prudp", {})
    assert Holder.decode(record.encode()) == record


def test_lists_are_not_shared_between_records() -> None:
    first, second = Holder(), Holder()
    first.items.append(1)
    first.table[1] = 2
    first.one.key = 3
    first.url.params["a"] = "1"
    assert second == Holder()


def test_an_unknown_keyword_is_an_error() -> None:
    with pytest.raises(TypeError, match="nope"):
        Privilege(nope=1)


def test_equality_and_repr() -> None:
    assert Privilege(key=1) != Privilege(key=2)
    assert Privilege(key=1) != Longer(key=1)
    assert repr(Privilege(key=1, name="a")) == "Privilege(key=1, name=<str of 1>)"


def test_leftover_bytes_are_an_error() -> None:
    data = bytes.fromhex("01000000010000ffee")
    with pytest.raises(DecodeError, match="Privilege: 2 bytes left over"):
        Privilege.decode(data)
    assert Privilege.decode_partial(data) == (Privilege(key=1), b"\xff\xee")


def test_a_decode_error_names_the_path() -> None:
    data = bytes.fromhex("020000000100000001000002")
    with pytest.raises(DecodeError) as caught:
        Reply.decode(data + bytes(6))
    assert str(caught.value) == "Reply.results[1].name: string has length 0"
    with pytest.raises(DecodeError) as caught:
        Privilege.decode(b"\x01")
    assert str(caught.value) == "Privilege.key: needs 4 bytes, 1 left"


def test_an_encode_error_names_the_path() -> None:
    with pytest.raises(EncodeError) as caught:
        Reply(results=[Privilege(), Privilege(key=-1)]).encode()
    assert str(caught.value).startswith("Reply.results[1].key: ")
    with pytest.raises(EncodeError) as caught:
        Holder(table={1: 256}).encode()
    assert str(caught.value).startswith("Holder.table[0].value: ")


def test_a_field_cannot_take_a_name_record_uses() -> None:
    with pytest.raises(SchemaError, match="encode"):

        class Bad(Record):
            encode = Bool(evidence="test")  # type: ignore[assignment]


def test_a_subclass_can_take_class_keywords() -> None:
    class Base(Record):
        tag = ""

        def __init_subclass__(cls, *, tag: str = "", **kwargs: object) -> None:
            super().__init_subclass__(**kwargs)
            cls.tag = tag

    class Tagged(Base, tag="x"):
        value = U8(evidence="test")

    assert Tagged.tag == "x"
    assert Tagged(value=1).encode() == b"\x01"


def test_a_field_cannot_be_listed_twice_in_one_class() -> None:
    with pytest.raises(SchemaError, match="already"):

        class Bad(Record):
            a = U8(evidence="test")
            b = a


def test_a_field_cannot_be_borrowed_by_another_class() -> None:
    with pytest.raises(SchemaError, match="already"):

        class Bad(Record):
            pid = Privilege.key

    assert Privilege.key.name == "key"


def test_a_field_may_be_called_self() -> None:
    class Odd(Record):
        self = U8(evidence="test")

    assert Odd.decode(b"\x07").self == 7
    assert Odd(self=7).encode() == b"\x07"
