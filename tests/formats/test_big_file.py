"""The archive of the overlay's package, and the commands that show it. Except for the last test,
the archives are invented, and packed here by hand."""

import re
import struct
import tracemalloc
import zlib
from collections.abc import Callable, Sequence
from hashlib import sha1
from pathlib import Path
from typing import Any

import pytest

from acb.__main__ import main
from acb.formats.big_file import BadBigFile, BigFile, update_manifest
from acb.formats.deflate import compress

LIST = "FileList.txt"
PACKAGE = Path(__file__).parents[2] / "runtime/assets/uplay/package-original/Main.pkz.cpf"
HEADER = 32
ENTRIES = [("Main/one.feu", b"first"), (LIST, b""), ("Fonts/two.png", b""), ("Main/3.xml", b"<x/>")]


def crc(name: str) -> int:
    return zlib.crc32(name.encode())


def archive(entries: Sequence[tuple[str, bytes]] = ENTRIES, listed: bytes | None = None) -> bytes:
    """`entries` are in the order of the data. The flag of each is its place there."""
    if listed is None:
        listed = "".join(f"{name}\r\n" for name, _ in entries).encode()
    contents = [listed if name == LIST else content for name, content in entries]
    count = len(entries)
    offset = HEADER + 17 * count
    rows = []
    for place, ((name, _), content) in enumerate(zip(entries, contents, strict=True)):
        rows.append((crc(name), offset, len(content), place % 256))
        offset += len(content)
    rows.sort()
    return b"".join(
        [
            struct.pack("<16s4I", b"[ GEAR BigFile ]", 111, 0xAA080004, count, 4242),
            *(struct.pack("<Q", row[1]) for row in rows),
            *(struct.pack("<I", row[2]) for row in rows),
            *(struct.pack("<I", row[0]) for row in rows),
            bytes(row[3] for row in rows),
            *contents,
        ]
    )


def index(data: bytes) -> list[tuple[int, int, int, int]]:
    """Hash, offset, size and flag of each entry, in the order of the index."""
    [count] = struct.unpack_from("<I", data, 24)
    values = struct.unpack_from(f"<{count}Q{count}I{count}I{count}B", data, HEADER)
    offsets, sizes, hashes, flags = (values[count * n : count * (n + 1)] for n in range(4))
    return list(zip(hashes, offsets, sizes, flags, strict=True))


def content_by_hash(data: bytes, name: str) -> bytes:
    """As the overlay finds it."""
    [(offset, size)] = [row[1:3] for row in index(data) if row[0] == crc(name)]
    return data[offset : offset + size]


def patched(data: bytes, offset: int, layout: str, *values: int | bytes) -> bytes:
    changed = bytearray(data)
    struct.pack_into(layout, changed, offset, *values)
    return bytes(changed)


def many(count: int) -> bytes:
    """An archive of `count` empty entries. Names of four characters never share a hash."""
    return archive([(LIST, b""), *((f"{number:04x}", b"") for number in range(count - 1))])


def peak(work: Callable[[], object]) -> int:
    """The most bytes that `work` holds at once."""
    tracemalloc.start()
    try:
        work()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "Main.pkz.cpf"
    path.write_bytes(compress(archive(), 6))
    return path


def failure(
    capsys: pytest.CaptureFixture[str], *arguments: str | Path, told_before: str = ""
) -> str:
    """What a command says that fails, which is one line."""
    with pytest.raises(SystemExit) as stopped:
        main(["overlay", *map(str, arguments)])
    assert isinstance(stopped.value.code, str)  # it goes to stderr, and the exit code is 1
    assert "\n" not in stopped.value.code
    assert stopped.value.code.startswith("error: ")
    assert capsys.readouterr().out == told_before
    return stopped.value.code


# reading and writing


@pytest.mark.parametrize("packed", [False, True])
def test_reading_and_writing_gives_the_same_bytes(packed: bool) -> None:
    data = archive()
    by_offset = sorted(index(data), key=lambda row: row[3])
    assert by_offset != index(data)  # or the two orders could be confused
    if packed:
        data = compress(data, 6)
    big_file = BigFile.read(data)
    assert big_file.names == [name for name, _ in ENTRIES]
    assert big_file.get("Main/one.feu") == b"first"
    assert big_file.get("Fonts/two.png") == b""
    assert big_file.get("Main/3.xml") == b"<x/>"
    assert big_file.write() == data


def test_writing_never_hands_back_what_was_read() -> None:
    data = zlib.compress(archive(), 0)
    assert BigFile.read(data).write() == compress(archive(), 6) != data


def test_an_added_entry_is_found_by_its_hash() -> None:
    big_file = BigFile.read(archive())
    names = [f"PS3/{number}.png" for number in range(20)]
    for name in names:
        big_file.put(name, name.encode())
    data = big_file.write()
    hashes = [row[0] for row in index(data)]
    everything = [name for name, _ in ENTRIES] + names
    assert hashes == sorted(map(crc, everything))
    for name in names:
        assert content_by_hash(data, name) == name.encode()
    assert content_by_hash(data, "Main/one.feu") == b"first"
    assert content_by_hash(data, LIST).decode().split("\r\n") == [*everything, ""]
    again = BigFile.read(data)
    assert again.names == big_file.names == everything
    assert again.get(LIST) == big_file.get(LIST)
    # The first entry stays the first, with its flag.
    assert [row for row in index(data) if row[0] == crc("Main/one.feu")] == [
        (crc("Main/one.feu"), HEADER + 17 * len(everything), 5, 0)
    ]


def test_a_replaced_entry_moves_the_others() -> None:
    big_file = BigFile.read(archive())
    big_file.put("Main/one.feu", b"longer than before")
    assert big_file.write() == archive([("Main/one.feu", b"longer than before"), *ENTRIES[1:]])


@pytest.mark.parametrize("name", ["", LIST, "a\r\nb", "\x1b[2J", "é", "a" * 256])
def test_a_name_that_the_list_cannot_hold_is_not_put(name: str) -> None:
    big_file = BigFile.read(archive())
    with pytest.raises(ValueError) as refused:
        big_file.put(name, b"x")
    assert len(str(refused.value)) < 100
    assert big_file.write() == archive()


def test_the_longest_name_is_put_and_read() -> None:
    big_file = BigFile.read(archive())
    big_file.put("a" * 255, b"x")
    assert BigFile.read(big_file.write()).get("a" * 255) == b"x"


def test_put_adds_no_more_entries_than_are_read() -> None:
    big_file = BigFile.read(many(65_536))
    with pytest.raises(ValueError, match="65536"):
        big_file.put("one more", b"x")
    big_file.put("0000", b"x")
    assert BigFile.read(big_file.write()).get("0000") == b"x"


def test_two_names_with_one_hash_are_not_put() -> None:
    assert crc("plumless") == crc("buckeroo")
    big_file = BigFile.read(archive())
    big_file.put("plumless", b"x")
    with pytest.raises(ValueError, match="buckeroo.*plumless"):
        big_file.put("buckeroo", b"x")


COUNT = len(ENTRIES)
OFFSETS = HEADER
SIZES = OFFSETS + 8 * COUNT
HASHES = SIZES + 4 * COUNT
GOOD = archive()
DAMAGE = {
    "nothing": (b"", "header"),
    "short header": (GOOD[:31], "header"),
    "other file": (b"PK" + GOOD[2:], "header"),
    "wrong magic": (patched(GOOD, 20, "<I", 1), "0x00000001"),
    "endless count": (patched(GOOD, 24, "<I", 2**32 - 1), "4294967295 entries"),
    "no entries": (patched(GOOD, 24, "<I", 0), LIST),
    "short index": (GOOD[: HASHES + 3], "4 entries"),
    "short data": (GOOD[:-1], "past the end"),
    "more data": (GOOD + b"x", "follow the data: 1"),
    "offset past the end": (patched(GOOD, OFFSETS, "<Q", 2**64 - 1), "entry 0"),
    "size past the end": (patched(GOOD, SIZES, "<I", 2**32 - 1), "entry 0"),
    "data within the index": (patched(GOOD, OFFSETS, "<Q", 0), "entry 0"),
    "wrong hash": (
        patched(GOOD, HASHES + 4 * (COUNT - 1), "<I", 2**32 - 1),
        "hash",
    ),
    "unsorted index": (
        patched(GOOD, HASHES, "<2I", *struct.unpack_from("<2I", GOOD, HASHES)[::-1]),
        "not sorted",
    ),
    "no list": (archive([("a", b"x")]), LIST),
    "entry without a name": (archive(listed=b"Main/one.feu\r\nFileList.txt\r\n"), "2 names"),
    "name twice": (
        archive(listed=b"Main/one.feu\r\nFileList.txt\r\nMain/one.feu\r\nMain/3.xml\r\n"),
        "Main/one.feu",
    ),
    "other order in the list": (
        archive(listed=b"Main/3.xml\r\nFileList.txt\r\nFonts/two.png\r\nMain/one.feu\r\n"),
        "Main/3.xml",
    ),
    "name with an escape": (archive([(LIST, b""), ("\x1b[2J", b"")]), "name 2"),
    "long name": (archive([(LIST, b""), ("a" * 256, b"")]), "name 2"),
    "too many entries": (many(65_537), "65537 entries"),
    "too many names": (archive([(LIST, b"")], b"ab\r\n" * 100_000), "100000 names"),
    "zlib cut off": (compress(GOOD, 6)[:-1], "cut off"),
    "zlib damaged": (compress(GOOD, 6)[:-4] + b"abcd", "zlib"),
    "zlib and more": (compress(GOOD, 6) + b"x", "after"),
    "too large": (b"[ GEAR BigFile ]" + bytes(64 * 1024 * 1024), "64 MB"),
    "too large unpacked": (zlib.compress(bytes(64 * 1024 * 1024 + 1)), "64 MB"),
}


@pytest.mark.parametrize("damage", list(DAMAGE))
def test_a_damaged_archive_is_refused(damage: str) -> None:
    data, told = DAMAGE[damage]
    with pytest.raises(BadBigFile, match=re.escape(told)) as refused:
        BigFile.read(data)
    assert str(refused.value).isprintable()
    assert len(str(refused.value)) < 200


def test_names_are_counted_before_they_are_taken_apart() -> None:
    data, _ = DAMAGE["too many names"]

    def read() -> None:
        with pytest.raises(BadBigFile):
            BigFile.read(data)

    assert peak(read) < 4 * len(data)


@pytest.mark.skipif(not PACKAGE.exists(), reason=f"no original package at {PACKAGE}")
def test_the_originals_survive() -> None:
    original = PACKAGE.read_bytes()
    written = BigFile.read(original).write()
    assert sha1(written).hexdigest() == "8414b692172d214638f382cae2429a60e60eef51"
    manifest = PACKAGE.with_name("Main.pkg").read_bytes()
    assert sha1(manifest).hexdigest() == "067b0a3098706a266f78c054b379c9368b24c2bf"
    assert update_manifest(manifest, BigFile.read(original), len(written)) == manifest


# the manifest

MANIFEST = (
    b'<?xml version="1.0"?><Packages><Package><BigFile Size="999">Main.pkz.cpf</BigFile><FileList>'
    b'<File Size="5">Main\\one.feu</File>'
    b'<File Size="0">Main\\..\\Fonts/two.png</File>'
    b'<File Size="4">Main\\3.xml</File>'
    b"</FileList><MovieList /></Package></Packages>"
)


def test_a_manifest_that_fits_stays_as_it_is() -> None:
    assert update_manifest(MANIFEST, BigFile.read(archive()), 999) == MANIFEST


def test_the_manifest_follows_the_archive() -> None:
    big_file = BigFile.read(archive())
    big_file.put("Fonts/two.png", b"1234567")
    big_file.put("PS3/a&b.png", b"12")
    big_file.put("Main/Bitmaps/c.png", b"1")
    expected = (
        MANIFEST.replace(b'"999"', b'"1234"')
        .replace(b'<File Size="0">', b'<File Size="7">')
        .replace(
            b"</FileList>",
            b'<File Size="2">Main\\..\\PS3\\a&amp;b.png</File>'
            b'<File Size="1">Main\\Bitmaps/c.png</File></FileList>',
        )
    )
    updated = update_manifest(MANIFEST, big_file, 1234)
    assert updated == expected
    assert update_manifest(updated, big_file, 1234) == expected


@pytest.mark.parametrize("missing", [b"<BigFile ", b"<FileList>"])
def test_another_document_is_no_manifest(missing: bytes) -> None:
    with pytest.raises(BadBigFile, match="manifest"):
        update_manifest(MANIFEST.replace(missing, b"<x>"), BigFile.read(archive()), 1)


# the commands


def test_list_shows_size_and_name(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["overlay", "list", str(file)])
    lines = capsys.readouterr().out.splitlines()
    assert [line.split() for line in lines] == [
        ["SIZE", "NAME"],
        ["5", "Main/one.feu"],
        ["55", LIST],
        ["0", "Fonts/two.png"],
        ["4", "Main/3.xml"],
    ]


@pytest.mark.parametrize("there", [False, True])
def test_extract_writes_every_entry(
    file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], there: bool
) -> None:
    folder = tmp_path / "deep" / "out"
    if there:
        folder.mkdir(parents=True)
    main(["overlay", "extract", str(file), str(folder)])
    assert "4 files" in capsys.readouterr().out
    found = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }
    big_file = BigFile.read(archive())
    assert found == {name: big_file.get(name) for name in big_file.names}


@pytest.mark.parametrize(
    "name", ["../x", "C:/x", "a\\..\\..\\x", "/x", "a/../../x", "NUL", "x.", "x?"]
)
def test_extract_stays_in_its_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    file = tmp_path / "in.big"
    file.write_bytes(archive([("good", b"1"), (LIST, b""), (name, b"2")]))
    told = failure(capsys, "extract", file, tmp_path / "a" / "out")
    assert name in told
    assert list(tmp_path.iterdir()) == [file]  # not even the good one was written


@pytest.mark.parametrize("names", [("Main/One", "main/oNE"), ("a", "A/b"), ("a/b/c", "a/b")])
def test_extract_refuses_two_names_for_one_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], names: tuple[str, str]
) -> None:
    file = tmp_path / "in.big"
    file.write_bytes(archive([(names[0], b"1"), (LIST, b""), (names[1], b"2")]))
    told = failure(capsys, "extract", file, tmp_path / "out")
    assert names[0] in told and names[1] in told
    assert list(tmp_path.iterdir()) == [file]


def test_extract_refuses_a_deep_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    name = "a/" * 130 + "a"
    file = tmp_path / "in.big"
    file.write_bytes(archive([(LIST, b""), (name, b"1")]))
    assert name not in failure(capsys, "extract", file, tmp_path / "out")
    assert list(tmp_path.iterdir()) == [file]


def test_extract_checks_many_folders_in_little_memory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("acb.overlay.SIZE_LIMIT", 2_000_000)  # as much is set aside to read a file
    deep = [(f"{number:04}/" + "a/" * 124 + "x", b"") for number in range(1000)]
    file = tmp_path / "in.big"
    file.write_bytes(archive([(LIST, b""), *deep, ("b/c", b""), ("b", b"")]))
    # The names alone are less than 1 MB, all their folders 20 times as much.
    assert peak(lambda: failure(capsys, "extract", file, tmp_path / "out")) < 5_000_000


def test_extract_says_that_the_folder_is_incomplete(
    file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Path.open

    def full(path: Path, *arguments: Any, **named: Any) -> Any:
        if path.name == "3.xml":
            raise OSError(28, "No space left on device", str(path))
        return real(path, *arguments, **named)

    monkeypatch.setattr(Path, "open", full)
    told = failure(capsys, "extract", file, tmp_path / "out")
    assert "incomplete" in told and "No space left" in told and str(tmp_path / "out") in told
    assert (tmp_path / "out/Main/one.feu").read_bytes() == b"first"


def test_extract_refuses_a_folder_in_use(
    file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "mine").write_bytes(b"mine")
    assert "not empty" in failure(capsys, "extract", file, folder)
    assert [path.name for path in folder.iterdir()] == ["mine"]
    failure(capsys, "extract", file, folder / "mine")
    assert (folder / "mine").read_bytes() == b"mine"


@pytest.mark.parametrize("packed", [False, True])
def test_verify_passes_a_good_archive(
    file: Path, capsys: pytest.CaptureFixture[str], packed: bool
) -> None:
    if not packed:
        file.write_bytes(archive())
    main(["overlay", "verify", str(file)])
    first, second = capsys.readouterr().out.splitlines()
    assert first == f"writing {file} again to compare; a large one takes minutes"
    assert "4 entries" in second


@pytest.mark.parametrize(
    ("data", "told"),
    [
        (DAMAGE["wrong hash"][0], "hash"),
        (DAMAGE["unsorted index"][0], "not sorted"),
        (DAMAGE["entry without a name"][0], "2 names"),
    ],
)
def test_verify_fails(
    file: Path, capsys: pytest.CaptureFixture[str], data: bytes, told: str
) -> None:
    file.write_bytes(data)
    message = failure(capsys, "verify", file)
    assert told in message and str(file) in message


def test_verify_fails_if_writing_gives_other_bytes(
    file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file.write_bytes(zlib.compress(GOOD, 0))
    before = f"writing {file} again to compare; a large one takes minutes\n"
    message = failure(capsys, "verify", file, told_before=before)
    assert "other bytes" in message and str(file) in message


@pytest.mark.parametrize("command", ["list", "extract", "verify"])
def test_a_command_says_what_is_wrong_with_the_file(
    file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    rest = [tmp_path / "out"] if command == "extract" else []
    file.write_bytes(GOOD[:-1])
    message = failure(capsys, command, file, *rest)
    assert str(file) in message and "past the end" in message
    file.unlink()
    failure(capsys, command, file, *rest)
    assert not (tmp_path / "out").exists()
