"""The build of the folder that the overlay downloads from. Tests with the originals are skipped
where those are missing, and all others use invented files."""

import os
import re
import struct
import zlib
from collections.abc import Iterator
from hashlib import sha1
from pathlib import Path

import overlay_page
import pytest
from links import link

from acb.__main__ import main
from acb.formats.big_file import BigFile, update_manifest
from acb.formats.catalog import load_catalog
from acb.overlay import build as build_module
from acb.overlay.build import KNOWN_INPUTS, BuildError, build
from acb.web import ContentFolder, pictures

UPLAY = Path(__file__).parents[2] / "runtime/assets/uplay"
ARCHIVE = "Packages/1.0.1/Main.pkz.cpf"
MANIFEST = "Packages/1.0.1/Main.pkg"
ENGLISH = "UPlay10/Localized/en-us.xml"
FRENCH = "UPlay10/Localized/fr-fr.xml"
ICONS = "Games/Common/iconList.xml"
PICTURE = "Games/ACB/gameImg/logo.jpg"

TEXTS = b"""<t id="1" name="Other" text="Visit us" />
<t id="42" name="Carousel_comingsoon" text="Visit us" />\r
<t id="43" name="Carousel_comingsoon2" text="Leave me" />
"""
SETTINGS = b'<item platforms="pc,xbox360">\r\n</item>\r\n<item>\n'


EMPTY = struct.pack("<16s4I", b"[ GEAR BigFile ]", 111, 0xAA080004, 1, 7) + (
    struct.pack("<QIIB", 49, 14, zlib.crc32(b"FileList.txt"), 0) + b"FileList.txt\r\n"
)


def packed(names: dict[str, bytes]) -> bytes:
    """An archive that is not compressed, which would take long."""
    listed = "".join(f"{name}\r\n" for name in ("FileList.txt", *names)).encode()
    big_file = BigFile.read(EMPTY)
    for name, content in names.items():
        big_file.put(name, content)
    assert big_file.get("FileList.txt") == listed
    return big_file.write()


def digest(path: Path) -> tuple[int, str]:
    content = path.read_bytes()
    return len(content), sha1(content).hexdigest()


def tree(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


# with the originals


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    for name in (*KNOWN_INPUTS, f"content/{ENGLISH}", f"content/{ICONS}"):
        if not (UPLAY / name).is_file():
            pytest.skip(f"Ubisoft's file is not here: {UPLAY / name}")
    target = tmp_path_factory.mktemp("data") / "content"
    build(UPLAY, target, replace=False, tell=lambda line: None)
    return target


def test_the_package_is_the_known_one(built: Path) -> None:
    assert digest(built / ARCHIVE) == (2_064_140, "64af7d6ced19e70001e86c4f960987f5c6d1eb75")
    assert digest(built / MANIFEST) == (6_918, "86ca1c3b02fbb81dba9efe7179f78e1e0a6984e3")
    archive = BigFile.read((built / ARCHIVE).read_bytes())
    page = archive.get("Main/Main.feu")
    assert (len(page), sha1(page).hexdigest()) == (
        712_462,
        "0abd8df84f7714d98da5e14e160aef4b90159aae",
    )
    settings = archive.get("Main/config.xml")
    assert (len(settings), sha1(settings).hexdigest()) == (
        3_311,
        "49414e8979f2c2587d6439bcb93e2166b8c533ee",
    )


def test_the_manifest_follows_from_the_archive(built: Path) -> None:
    packed = (built / ARCHIVE).read_bytes()
    manifest = (UPLAY / "package-original/Main.pkg").read_bytes()
    updated = update_manifest(manifest, BigFile.read(packed), len(packed))
    assert sha1(updated).hexdigest() == "86ca1c3b02fbb81dba9efe7179f78e1e0a6984e3"


def test_nothing_is_missing_but_the_two_lost_pictures(built: Path) -> None:
    folder = ContentFolder(built)
    catalog = load_catalog(UPLAY / "catalog.json")
    assert folder.missing(pictures(catalog)) == []
    listed = (built / ICONS).read_text(encoding="utf-8")
    icons = re.findall(r'(?:imageUrl|smallUrl)="/([^"]+)"', listed)
    assert len(icons) > 10
    assert folder.missing(icons) == [
        "Games/SC5/profile/SamFisher_s.png",
        "Games/SKT/profile/Shaun_s.png",
    ]


def test_all_other_files_are_copies(built: Path) -> None:
    source, target = tree(UPLAY / "content"), tree(built)
    for name in (ARCHIVE, MANIFEST):
        source.pop(name, None)
        del target[name]
    different = [name for name in source if target.pop(name) != source[name]]
    assert target == {}
    assert different == [ENGLISH]


# with invented files


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Files that stand for the originals, with their own hashes as the known ones."""
    folder = tmp_path / "uplay"
    archive = packed(
        {
            "Main/Main.feu": overlay_page.page(),
            "Main/Bitmaps/old_gen_redirect.png": b"an old picture",
            "Main/config.xml": SETTINGS,
        }
    )
    logo = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 200, 100)
    files = {
        "package-original/Main.pkz.cpf": archive,
        "package-original/Main.pkg": b'<P><BigFile Size="1">M</BigFile><FileList></FileList></P>',
        "splash/uplay-splash.png": b"a splash",
        "logo/uplay_logo.png": logo,
        "ps3buttons/X.png": b"x",
        "ps3buttons/circle.png": b"o",
        "ps3buttons/triangle.png": b"t",
    }
    assert files.keys() == KNOWN_INPUTS.keys()
    known = {name: sha1(content).hexdigest() for name, content in files.items()}
    monkeypatch.setattr(build_module, "KNOWN_INPUTS", known)
    files |= {
        f"content/{ENGLISH}": TEXTS,
        f"content/{FRENCH}": TEXTS,
        f"content/{ICONS}": b"<icons/>",
        f"content/{PICTURE}": TEXTS,  # which is no text of the overlay
        f"content/{ARCHIVE}": b"built by another program",
        f"content/{MANIFEST}": b"built by another program",
    }
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    return folder


@pytest.fixture
def target(tmp_path: Path) -> Path:
    return tmp_path / "data" / "content"


def told(source: Path, target: Path, *, replace: bool = False) -> list[str]:
    lines: list[str] = []
    build(source, target, replace=replace, tell=lines.append)
    return lines


@pytest.fixture
def unchanged(source: Path) -> Iterator[None]:
    before = tree(source)
    yield
    assert tree(source) == before


@pytest.mark.usefixtures("unchanged")
def test_what_goes_into_the_package(source: Path, target: Path) -> None:
    lines = told(source, target)
    assert "seconds" in lines[0]
    assert "6 files written" in lines[-1]
    data = (target / ARCHIVE).read_bytes()
    archive = BigFile.read(data)
    assert archive.names[-4:] == [
        "Main/Bitmaps/uplay_logo.png",
        "PS3/X.png",
        "PS3/circle.png",
        "PS3/triangle.png",
    ]
    assert archive.get("Main/Bitmaps/old_gen_redirect.png") == b"a splash"
    assert archive.get("PS3/circle.png") == b"o"
    assert archive.get("Main/config.xml") == SETTINGS.replace(b"xbox360", b"xbox360,ps3")
    page = archive.get("Main/Main.feu")
    # The size of the logo, from its file.
    assert struct.pack("<HHH", 904, 200, 100) + b"Bitmaps/uplay_logo.png" in page
    manifest = (target / MANIFEST).read_bytes()
    assert b'<BigFile Size="%d">' % len(data) in manifest
    assert b'<File Size="%d">Main\\Main.feu</File>' % len(page) in manifest


@pytest.mark.usefixtures("unchanged")
def test_only_the_one_caption_changes(source: Path, target: Path) -> None:
    told(source, target)
    expected = TEXTS.replace(b'soon" text="Visit us"', b'soon" text="Coming Soon"')
    assert expected != TEXTS
    assert (target / ENGLISH).read_bytes() == (target / FRENCH).read_bytes() == expected
    assert (target / PICTURE).read_bytes() == TEXTS


def test_texts_without_the_caption_are_told(source: Path, target: Path) -> None:
    (source / "content" / FRENCH).write_bytes(b"<t/>")
    [line] = [line for line in told(source, target) if "Carousel_comingsoon" in line]
    assert "fr-fr.xml" in line
    assert (target / FRENCH).read_bytes() == b"<t/>"


NAMES = [*KNOWN_INPUTS, f"content/{ENGLISH}", f"content/{ICONS}"]


@pytest.mark.parametrize("name", NAMES)
def test_a_missing_input_writes_nothing(source: Path, target: Path, name: str) -> None:
    (source / name).unlink()
    with pytest.raises(BuildError) as stopped:
        told(source, target)
    assert str(source / name) in str(stopped.value)
    assert "\n" not in str(stopped.value)
    assert not target.exists()


@pytest.mark.parametrize("name", KNOWN_INPUTS)
def test_an_input_that_differs_writes_nothing(source: Path, target: Path, name: str) -> None:
    with (source / name).open("ab") as file:
        file.write(b"\0")
    with pytest.raises(BuildError) as stopped:
        told(source, target)
    assert f"{source / name} is not the original" in str(stopped.value)
    assert not target.exists()


def test_a_page_that_cannot_be_edited_writes_nothing(
    source: Path, target: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = packed({"Main/Main.feu": b"no page", "Main/config.xml": SETTINGS})
    name = "package-original/Main.pkz.cpf"
    (source / name).write_bytes(archive)
    monkeypatch.setitem(build_module.KNOWN_INPUTS, name, sha1(archive).hexdigest())
    with pytest.raises(BuildError, match="7 bytes"):
        told(source, target)
    assert not target.exists()


def test_a_file_of_the_owner_is_kept(source: Path, target: Path) -> None:
    told(source, target)
    made = tree(target)
    (target / PICTURE).write_bytes(b"a better picture")
    (target / "Games/own.png").write_bytes(b"not from here")
    (target / ICONS).unlink()

    lines = told(source, target)
    [kept] = [line for line in lines if line.startswith("kept ")]
    assert str(target / PICTURE) in kept
    assert "--replace" in kept
    assert "1 files written, 4 were there already, 1 left" in lines[-1]
    own = {"Games/own.png": b"not from here"}
    assert tree(target) == made | own | {PICTURE: b"a better picture"}

    lines = told(source, target, replace=True)
    assert not [line for line in lines if line.startswith("kept ")]
    assert "1 files written, 5 were there already, 0 left" in lines[-1]
    assert tree(target) == made | own


def test_equal_files_are_left_alone(source: Path, target: Path) -> None:
    told(source, target)
    before = {path: path.stat().st_mtime_ns for path in target.rglob("*")}
    assert "0 files written, 6 were there already" in told(source, target, replace=True)[-1]
    assert {path: path.stat().st_mtime_ns for path in target.rglob("*")} == before


def test_a_file_is_there_whole_or_not_at_all(
    source: Path, target: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(unfinished: Path, path: Path) -> None:
        assert unfinished.parent == path.parent
        assert not path.exists()
        raise PermissionError(13, "in use")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(BuildError, match="incomplete.*in use"):
        told(source, target)
    assert tree(target) == {}


def test_the_originals_are_no_target(source: Path) -> None:
    before = tree(source)
    with pytest.raises(BuildError, match="must stay"):
        told(source, source / "content", replace=True)
    assert tree(source) == before


@pytest.mark.parametrize("place", ["", "content"])
def test_the_originals_are_not_reached_through_links(
    source: Path, tmp_path: Path, place: str
) -> None:
    """The target is a link into the source, or the source's `content` is one to the target."""
    before = tree(source)
    if place:
        real = (source / place).rename(tmp_path / "real")
        link(source / place, real)
        targets = [real, real / "Games", tmp_path / "real/.."]
    else:
        link(tmp_path / "linked", source / "content")
        targets = [tmp_path / "linked", tmp_path]
    for target in targets:
        with pytest.raises(BuildError, match="must stay"):
            told(source, target, replace=True)
    assert tree(tmp_path / "real" if place else source) == (
        {name.removeprefix("content/"): data for name, data in before.items() if "content/" in name}
        if place
        else before
    )


@pytest.mark.parametrize("replace", [False, True])
@pytest.mark.parametrize("exists", [True, False])
def test_nothing_is_written_through_a_link_out_of_the_folder(
    source: Path, target: Path, tmp_path: Path, exists: bool, replace: bool
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    target.mkdir(parents=True)
    link(target / "Games", outside)
    if exists:
        for name in (PICTURE, ICONS):
            path = outside / Path(name).relative_to("Games")
            path.parent.mkdir(parents=True)
            path.write_bytes(b"of somebody else")
    else:
        outside.rmdir()
    before = tree(outside)
    with pytest.raises(BuildError, match="leads out of"):
        told(source, target, replace=replace)
    assert tree(outside) == before
    assert os.listdir(target) == ["Games"]


def test_a_link_within_the_folder_is_followed(source: Path, target: Path) -> None:
    (target / "elsewhere").mkdir(parents=True)
    link(target / "Games", target / "elsewhere")
    told(source, target)
    assert (target / "elsewhere/ACB/gameImg/logo.jpg").read_bytes() == TEXTS


def test_a_link_that_leads_nowhere_is_kept(source: Path, target: Path) -> None:
    (target / PICTURE).parent.mkdir(parents=True)
    gone = target / "gone"
    gone.mkdir()
    link(target / PICTURE, gone)
    gone.rmdir()
    [kept] = [line for line in told(source, target) if line.startswith("kept ")]
    assert str(target / PICTURE) in kept
    assert os.path.lexists(target / PICTURE)


@pytest.mark.parametrize("name", ["", "Games", "Games/ACB", PICTURE])
def test_what_is_in_the_way_is_found_before_writing(source: Path, target: Path, name: str) -> None:
    """A file for a folder, and a folder for a file."""
    place = target / name
    place.parent.mkdir(parents=True, exist_ok=True)
    if name == PICTURE:
        place.mkdir()
    else:
        place.write_bytes(b"in the way")
    before = tree(target.parent)
    with pytest.raises(BuildError) as stopped:
        told(source, target)
    assert str(place) in str(stopped.value)
    assert "incomplete" not in str(stopped.value)
    assert tree(target.parent) == before


@pytest.mark.parametrize("own", [ARCHIVE, MANIFEST])
@pytest.mark.parametrize("partner", ["missing", "equal"])
def test_the_package_and_its_manifest_stay_together(
    source: Path, target: Path, own: str, partner: str
) -> None:
    told(source, target)
    made = tree(target)
    (target / own).write_bytes(b"the owner's")
    [other] = {ARCHIVE, MANIFEST} - {own}
    if partner == "missing":
        (target / other).unlink()
    before = tree(target)

    lines = told(source, target)
    [left] = [line for line in lines if "--replace" in line]
    assert str(target / ARCHIVE) in left
    assert str(target / MANIFEST) in left
    assert "0 files written, 4 were there already, 2 left" in lines[-1]
    assert tree(target) == before

    told(source, target, replace=True)
    assert tree(target) == made


def test_the_package_of_the_go_server_is_left_out_in_any_case(source: Path, target: Path) -> None:
    folder = source / "content/Packages"
    folder.rename(source / "content/other")
    (source / "content/other").rename(source / "content/PACKAGES")
    assert "6 files written" in told(source, target)[-1]
    assert (target / ARCHIVE).read_bytes() != b"built by another program"


def test_a_text_in_another_case_has_the_caption_too(source: Path, target: Path) -> None:
    text = source / "content/UPlay10/Localized/fr-fr.xml"
    text.rename(text.with_name("FR-FR.XML"))
    told(source, target)
    assert b"Coming Soon" in (target / "UPlay10/Localized/FR-FR.XML").read_bytes()


def test_a_part_of_the_owner_is_not_touched(source: Path, target: Path) -> None:
    parts = [target / f"{name}.part" for name in (PICTURE, ARCHIVE)]
    for part in parts:
        part.parent.mkdir(parents=True)
        part.write_bytes(b"the owner's")
    told(source, target)
    assert [part.read_bytes() for part in parts] == [b"the owner's"] * 2


def test_an_interrupted_write_leaves_nothing_unfinished(
    source: Path, target: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(unfinished: Path, path: Path) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("os.replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        told(source, target)
    assert tree(target) == {}


def test_a_pair_that_was_moved_by_half_is_told(
    source: Path, target: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    move = os.replace
    moves: list[str] = []

    def fail(unfinished: Path, path: Path) -> None:
        if path.name.startswith("Main."):
            moves.append(path.name)
            assert len(tree(path.parent)) == 2  # both are complete before the first move
            if len(moves) == 2:
                raise PermissionError(13, "in use")
        move(unfinished, path)

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(BuildError, match="in use.*repeat with --replace"):
        told(source, target)
    monkeypatch.undo()
    assert not [name for name in tree(target) if name.endswith(".part")]


# the command


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    file = tmp_path / "acb.toml"
    file.write_text('[server]\nassets = "."\ndata = "data"\n', encoding="utf-8")
    return file


def test_the_command_takes_the_folders_of_the_settings(
    source: Path, target: Path, settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["overlay", "build", "--config", str(settings)])
    assert "6 files written" in capsys.readouterr().out
    assert (target / ARCHIVE).is_file()
    (target / PICTURE).write_bytes(b"changed")
    main(["overlay", "build", "--config", str(settings), "--replace"])
    assert (target / PICTURE).read_bytes() == TEXTS


def test_the_command_takes_another_source(
    source: Path, target: Path, settings: Path, tmp_path: Path
) -> None:
    other = source.rename(tmp_path / "elsewhere")
    arguments = ["overlay", "build", "--config", str(settings)]
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert str(stopped.value.code).startswith("error: there is no ")
    main([*arguments, "--source", str(other)])
    assert (target / ARCHIVE).is_file()
