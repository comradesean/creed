"""The XML that the overlay posts, and what somebody else could send in its place."""

import contextlib
import itertools
import string
import tracemalloc

import pytest

from acb.web.requests import BadRequest, read_fields, read_value

SECRET = "Invented-Secret"

#: As docs/mainfeu-map.md, 3.2, has it from the page.
PURCHASE = """<BuyRewardRESTXML xmlns="http://tempuri.org/">
  <accountType>UplayPoint</accountType>
  <rewardCode>ACBREWARD02</rewardCode>
</BuyRewardRESTXML>"""
CONTRACTS = (
    'xmlns="http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade'
    '.DataContracts" xmlns:i="http://tempuri.org"'
)


def refused(body: bytes) -> bool:
    """By both, without a word of the body."""
    for read in (
        lambda: read_value(body, "rewardCode"),
        lambda: read_fields(body, "KeyValuePair", "Key", "Value"),
    ):
        with pytest.raises(BadRequest) as caught:
            read()
        assert SECRET not in str(caught.value)
        assert caught.value.__cause__ is None
        assert caught.value.__suppress_context__ or caught.value.__context__ is None
    return True


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_the_code_of_a_reward_is_read(encoding: str) -> None:
    assert read_value(PURCHASE.encode(encoding), "rewardCode") == "ACBREWARD02"


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("<rewardCode>A</rewardCode>", "A"),
        ("<x:a xmlns:x='urn:x'><x:rewardCode> A&amp;<![CDATA[B]]>\n</x:rewardCode></x:a>", "A&B"),
        ("<x:rewardCode>A</x:rewardCode>", "A"),  # that the prefix stands for nothing is no matter
        ("<a><b><rewardCode>A<!-- no -->B</rewardCode></b></a>", "AB"),
        ("<a><rewardCode/><rewardCode>A</rewardCode><rewardCode>B</rewardCode></a>", "A"),
        ("<a><rewardCode> </rewardCode></a>", None),
        ("<a><other>A</other></a>", None),
        ("<a rewardCode='A'/>", None),
    ],
)
def test_a_value_is_found_by_its_local_name(body: str, found: str | None) -> None:
    assert read_value(body.encode(), "rewardCode") == found


def test_fields_are_read_as_they_are() -> None:
    """A space can be a part of a password."""
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
    <ArrayOfKeyValuePair {CONTRACTS}>
      <KeyValuePair><Key>Password</Key><Value> a &lt; é </Value></KeyValuePair>
      <KeyValuePair><Value>first</Value><Key> Email </Key></KeyValuePair>
      <KeyValuePair><Key>FirstName</Key><Value/></KeyValuePair>
      <KeyValuePair><Key>LastName</Key></KeyValuePair>
      <KeyValuePair><Key>Gender</Key><Value>1</Value></KeyValuePair>
      <KeyValuePair><Key>Gender</Key><Value>2</Value></KeyValuePair>
      <Other><Key>No</Key><Value>no</Value></Other>
      <Key>No</Key>
    </ArrayOfKeyValuePair>"""
    assert read_fields(body.encode(), "KeyValuePair", "Key", "Value") == {
        "Password": " a < é ",
        "Email": "first",
        "FirstName": "",
        "LastName": "",
        "Gender": "2",
    }


def test_a_field_needs_a_name() -> None:
    body = b"<a><KeyValuePair><Value>x</Value></KeyValuePair></a>"
    with pytest.raises(BadRequest):
        read_fields(body, "KeyValuePair", "Key", "Value")


@pytest.mark.parametrize(
    "body",
    [
        "",
        " ",
        SECRET,
        f"rewardCode={SECRET}",
        f"<a>{SECRET}",
        f"<a>{SECRET}</b>",
        f"<a/>{SECRET}",
        f"<a>&{SECRET};</a>",
        f"<a>{SECRET}\x00</a>",
        f"<a b='{SECRET}' b=''/>",
    ],
)
def test_what_is_no_xml_is_refused(body: str) -> None:
    assert refused(body.encode())


def test_broken_characters_are_refused() -> None:
    assert refused(b"<a>\xff\xfe</a>")
    assert refused(b"\xff\xfe<\x00a\x00>\x00\x00\xdc<\x00/\x00a\x00>\x00")


DOCUMENT_TYPES = {
    "empty": "<!DOCTYPE a>",
    "outside": f"<!DOCTYPE a SYSTEM 'http://192.0.2.1/{SECRET}'>",
    "entity": f"<!DOCTYPE a [<!ENTITY e '{SECRET}'>]>",
    "bomb": "<!DOCTYPE a [<!ENTITY e0 'xxxxxxxxxx'>"
    + "".join(f"<!ENTITY e{n} '{f'&e{n - 1};' * 10}'>" for n in range(1, 10))
    + "]>",
}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
@pytest.mark.parametrize("kind", DOCUMENT_TYPES)
def test_a_document_type_is_refused(kind: str, encoding: str) -> None:
    text = f"{DOCUMENT_TYPES[kind]}<a><rewardCode>A</rewardCode></a>"
    body = text.encode(encoding)
    assert refused(body)
    with pytest.raises(BadRequest, match="document type"):
        read_value(body, "rewardCode")


def test_only_the_encodings_of_the_overlay_are_read() -> None:
    """Python knows many more, and loads the module of each by its name."""
    for encoding in "iso-8859-1", "utf-7", "idna", "unicode_escape", "rot13", SECRET:
        assert refused(f"<?xml version='1.0' encoding='{encoding}'?><a/>".encode())


LIMIT = 64 * 1024  # of the listener
NAMES = ["".join(each) for each in itertools.product(string.ascii_letters, repeat=3)]


def peak(body: bytes) -> int:
    """The most memory of Python that both readers take for `body`, refused or not."""
    assert len(body) <= LIMIT
    tracemalloc.start()
    try:
        for read in (
            lambda: read_value(body, "rewardCode"),
            lambda: read_fields(body, "KeyValuePair", "Key", "Value"),
        ):
            with contextlib.suppress(BadRequest):
                read()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("names", ["distinct", "repeated"])
@pytest.mark.parametrize("shape", ["default", "prefix", "attributes", "on each element"])
def test_a_long_namespace_takes_little_memory(shape: str, names: str) -> None:
    """A parser that knows namespaces puts them before each name that it makes: 32 KB for each
    `<aa/>`, and it keeps those that differ."""
    long = "u" * (LIMIT // 2 - 200)
    count = LIMIT // 2 // 12
    used = NAMES[:count] if names == "distinct" else ["abc"] * count
    match shape:
        case "default":
            start, inside = f"<r xmlns='{long}'>", [f"<{each}/>" for each in used]
        case "prefix":
            start, inside = f"<r xmlns:p='{long}'>", [f"<p:{each}/>" for each in used]
        case "attributes" if names == "distinct":  # of one element, as none can be there twice
            all_of_them = " ".join(f"p:{each}=''" for each in used)
            start, inside = f"<r xmlns:p='{long}' {all_of_them}>", []
        case "attributes":
            start, inside = f"<r xmlns:p='{long}'>", ["<a p:abc=''/>"] * (count * 5 // 6)
        case _:
            start, inside = "<r>", [f"<{each} xmlns='{long[:1000]}'/>" for each in used[:60]]
    body = f"{start}{''.join(inside)}<rewardCode>A</rewardCode></r>".encode()
    assert peak(body) < 5_000_000
    assert read_value(body, "rewardCode") == "A"


def test_no_shape_of_a_body_is_too_much() -> None:
    deep = b"<a>" * (LIMIT // 7) + b"</a>" * (LIMIT // 7)
    assert read_value(deep, "rewardCode") is None
    assert read_fields(deep, "KeyValuePair", "Key", "Value") == {}
    assert refused(b"<a>" * (LIMIT // 3))
    many = b"<r>" + b"<a/>" * (LIMIT // 4) + b"</r>"
    assert read_value(many, "rewardCode") is None
    assert read_fields(many, "KeyValuePair", "Key", "Value") == {}
