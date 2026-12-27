"""The XML that the overlay posts, and what somebody else could send in its place."""

import contextlib
import itertools
import string
import time
import tracemalloc
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest

from acb.web.requests import BadRequest, Edit, read_edit, read_fields, read_value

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
    count = 250  # elements, or attributes of one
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
            start, inside = f"<r xmlns:p='{long}'>", ["<a p:abc=''/>"] * count
        case _:
            start, inside = "<r>", [f"<{each} xmlns='{long[:1000]}'/>" for each in used[:60]]
    body = f"{start}{''.join(inside)}<rewardCode>A</rewardCode></r>".encode()
    assert peak(body) < 5_000_000
    assert read_value(body, "rewardCode") == "A"


def test_no_shape_of_a_body_is_too_much() -> None:
    deep = b"<a>" * 256 + b"</a>" * 256
    assert read_value(deep, "rewardCode") is None
    assert read_fields(deep, "KeyValuePair", "Key", "Value") == {}
    assert refused(b"<a>" * (LIMIT // 3))
    lines = b"<r>" + b"\n" * (LIMIT - 7) + b"</r>"
    assert read_value(lines, "rewardCode") is None
    assert peak(lines) < 500_000


@pytest.mark.parametrize("shape", ["deep", "flat"])
def test_a_body_with_very_many_elements_is_refused(shape: str) -> None:
    """The longest that the overlay sends has 31. 64 KB can have 16,000, which hold up all players
    while they are read, and nobody has to prove who it is before."""
    if shape == "deep":
        body = b"<a>" * (LIMIT // 7) + b"</a>" * (LIMIT // 7)
        most = b"<a>" * 257 + b"</a>" * 257
    else:
        body = b"<r>" + b"<a/>" * (LIMIT // 5) + b"</r>"
        most = b"<r>" + b"<a/>" * 256 + b"</r>"
    assert refused(most)
    assert refused(body)
    assert peak(body) < 200_000


# The edits of the profile


def edit_of(call: str, *values: tuple[str, str]) -> Edit:
    item, name, value = {
        "Profile": ("UserProfileData", "Field", "Value"),
        "UserInfos": ("KeyValuePair", "Key", "Value"),
    }[call]
    root = Element(f"ArrayOf{item}")
    for key, text in values:
        entry = SubElement(root, item)
        SubElement(entry, name).text = key
        SubElement(entry, value).text = text
    return read_edit(tostring(root), call)


def packed(year: int, month: int, day: int) -> int:
    return year << 26 | month << 22 | day << 17


@pytest.mark.parametrize(
    ("call", "name", "text", "column", "value"),
    [
        ("Profile", "Quote", "Nothing%20is%20true", "quote", "Nothing%20is%20true"),
        ("Profile", "quote", "", "quote", ""),
        ("Profile", "QUOTE", "é" * 25, "quote", "é" * 25),
        ("Profile", "Quote", "%C3%A9" * 25, "quote", "%C3%A9" * 25),
        ("Profile", "Quote", "%26lt%3B" * 25, "quote", "%26lt%3B" * 25),  # each a `<`
        ("Profile", "Quote", "\U0001f600" * 25, "quote", "\U0001f600" * 25),
        ("Profile", "Quote", "100%", "quote", "100%"),
        ("Profile", "Avatar", "9", "avatar", "9"),
        ("Profile", "Avatar", "1234", "avatar", "1234"),
        ("Profile", "Avatar", "-1", "avatar", "-1"),
        ("UserInfos", "FirstName", "Zo%C3%A9", "first_name", "Zo%C3%A9"),
        ("UserInfos", "FirstName", "a" * 64, "first_name", "a" * 64),
        ("UserInfos", "LastName", "", "last_name", ""),
        ("UserInfos", "LastName", "Test\n ", "last_name", "Test"),
        ("UserInfos", "LastName", "Test%0A%20", "last_name", "Test"),
        ("UserInfos", "LastName", "Test%0d%0a", "last_name", "Test"),
        ("UserInfos", "FirstName", "Zo%C3%A9%0A", "first_name", "Zo%C3%A9"),
        ("UserInfos", "FirstName", "a" * 64 + "%0A", "first_name", "a" * 64),
        ("UserInfos", "FirstName", "%0A", "first_name", ""),
        ("UserInfos", "FirstName", "50%2520", "first_name", "50%2520"),  # typed: 50%20
        ("Profile", "Quote", "Nothing%20is%20true%0A", "quote", "Nothing%20is%20true"),
        ("UserInfos", "Gender", "F", "gender", "F"),
        ("UserInfos", "DateOfBirth", "03-02-1990", "date_of_birth", packed(1990, 2, 3)),
        ("UserInfos", "BirthDate", "29-2-2000", "date_of_birth", packed(2000, 2, 29)),
        ("UserInfos", "OptInUbisoft", "true", "opt_in", True),
        ("UserInfos", "OptInUbisoft", "False", "opt_in", False),
        ("UserInfos", "OptInThirdParty", "true", "third_party_opt_in", True),
        ("UserInfos", "Email", " player1@example.com ", "email", "player1@example.com"),
    ],
)
def test_an_edit_is_read(call: str, name: str, text: str, column: str, value: object) -> None:
    edit = edit_of(call, (name, text))
    assert (dict(edit.changes), edit.password, edit.left_out) == ({column: value}, None, ())
    assert text == "" or text not in repr(edit)


def test_a_long_blank_end_is_cut_at_once() -> None:
    start = time.perf_counter()
    assert edit_of("UserInfos", ("LastName", "a" + "%20" * 15_000)).changes == {"last_name": "a"}
    with pytest.raises(BadRequest):
        edit_of("UserInfos", ("LastName", "%20" * 15_000 + "a"))
    assert time.perf_counter() - start < 1


def test_a_new_password_is_read_as_it_is() -> None:
    edit = edit_of("UserInfos", ("PassWord", " Secret%201 "))
    assert (dict(edit.changes), edit.password) == ({}, " Secret%201 ")
    assert "Secret" not in repr(edit)


@pytest.mark.parametrize(
    ("call", "name", "text", "fault"),
    [
        ("Profile", "Quote", "a" * 26, "UseOfRestrictedWord"),
        ("Profile", "Quote", "%20" * 25 + "a", "UseOfRestrictedWord"),
        ("Profile", "Quote", "a\nb", "InvalidParameter"),
        ("Profile", "Quote", "a%0Ab", "InvalidParameter"),
        ("Profile", "Quote", "a%0db", "InvalidParameter"),
        ("Profile", "Quote", "a\u2028b", "InvalidParameter"),
        ("Profile", "Quote", "a%00b", "InvalidParameter"),
        ("Profile", "Quote", "a%EF%BF%BFb", "InvalidParameter"),
        ("Profile", "Avatar", "", "InvalidParameter"),
        ("Profile", "Avatar", "12345", "InvalidParameter"),
        ("Profile", "Avatar", "-2", "InvalidParameter"),
        ("Profile", "Avatar", "²", "InvalidParameter"),
        ("Profile", "Avatar", "9\n", "InvalidParameter"),
        ("UserInfos", "FirstName", "a" * 65, "InvalidParameter"),
        ("UserInfos", "LastName", "%C3%A9" * 65, "InvalidParameter"),
        ("UserInfos", "LastName", "a\nb", "InvalidParameter"),
        ("UserInfos", "Gender", "MF", "InvalidParameter"),
        ("UserInfos", "Gender", "", "InvalidParameter"),
        ("UserInfos", "Gender", "1", "InvalidParameter"),
        ("UserInfos", "Password", "invented1\n", "InvalidParameter"),
    ],
)
def test_an_edit_beyond_the_limits_is_refused(call: str, name: str, text: str, fault: str) -> None:
    with pytest.raises(BadRequest) as caught:
        edit_of(call, (name, text))
    assert caught.value.fault == fault
    assert text == "" or text not in str(caught.value)


@pytest.mark.parametrize(
    ("call", "name", "text"),
    [
        ("UserInfos", "DateOfBirth", "--"),
        ("UserInfos", "DateOfBirth", "31-02-1990"),
        ("UserInfos", "DateOfBirth", "1990-02-03"),
        ("UserInfos", "DateOfBirth", "03-02-0000"),
        ("UserInfos", "DateOfBirth", "\u0663-02-1990"),
        ("UserInfos", "OptInUbisoft", "maybe"),
        ("UserInfos", "OptInThirdParty", ""),
        ("UserInfos", "Timezone", "0"),
        ("UserInfos", "Quote", "x"),
        ("Profile", "Password", "invented1"),
        ("Profile", "Email", "player1@example.com"),
    ],
)
def test_what_cannot_be_stored_is_left_out(call: str, name: str, text: str) -> None:
    known = {"Profile": ("Avatar", "9"), "UserInfos": ("Gender", "M")}[call]
    edit = edit_of(call, (name, text), known)
    assert dict(edit.changes) == {known[0].lower(): known[1]}
    assert (edit.password, edit.left_out) == (None, (name.lower(),))


def test_the_last_of_the_same_field_counts() -> None:
    assert edit_of("Profile", ("Quote", "a"), ("quote", "b")).changes == {"quote": "b"}


def test_a_body_that_is_no_edit_is_refused() -> None:
    for body in b"", b"Quote=x", b"<a><UserProfileData><Value>x</Value></UserProfileData></a>":
        with pytest.raises(BadRequest) as caught:
            read_edit(body, "Profile")
        assert caught.value.fault == "InvalidParameter"
