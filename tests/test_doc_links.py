"""The links of the documents, and what the documents say of the Go server's files."""

import re
import subprocess
from collections.abc import Iterator
from functools import cache
from pathlib import Path, PurePosixPath
from posixpath import normpath
from urllib.parse import unquote

import pytest

_ROOT = Path(__file__).parents[1]

#: They tell how something was found, with the paths of that time. All other documents describe
#: the server of today.
_HISTORIES = (
    "docs/findings-log.md",
    "docs/implementation-notes.md",
    "docs/methodology.md",
    "docs/proto-open-questions.md",
    "docs/protocol-inventory.md",
    "research/notes/20??-??-??-*.md",
    "research/notes/go-parity.md",
    "research/notes/open-questions.md",
    "tests/fixtures/uplay_menu.md",
)
_GO_PATH = re.compile(r"(?<![\w/\\.-])(?:\.{1,2}[/\\])*(?:internal|cmd)[/\\][\w./\\-]*")
_GO_NOTE = (
    "Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in "
    "the tag `go-final`."
)

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_CODE = re.compile(r"(?<!`)(`+)(?!`)((?:(?!\n\s*\n).)+?)(?<!`)\1(?!`)", re.DOTALL)
_INLINE = re.compile(
    r"\]\(\s*(<[^>\n]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
_TAG = re.compile(r"<(?:a|img)\s[^>]*?\b(?:href|src)\s*=\s*(\"[^\"]*\"|'[^']*')", re.IGNORECASE)
_LINES = re.compile(r"L([1-9]\d*)(?:-L([1-9]\d*))?")
_DEFINITION = re.compile(r"^ {0,3}\[([^\]\n]+)\]:\s*(\S+)", re.MULTILINE)
_REFERENCE = re.compile(r"\]\[([^\]\n]+)\]")
_ELSEWHERE = re.compile(r"[a-z][a-z0-9+.-]*:|//", re.IGNORECASE)
_HEADING = re.compile(r" {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")
_NO_PARAGRAPH = re.compile(r"\s*(?:$|[#>|]|[-*+] |\d+[.)] |```|~~~)")


@cache
def _tracked() -> frozenset[str]:
    if not (_ROOT / ".git").exists():
        pytest.skip("this is not a checkout of git, which knows the files")
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=_ROOT, capture_output=True, check=True, encoding="utf-8"
    )
    return frozenset(name for name in listed.stdout.split("\0") if name)


@cache
def _tracked_folders() -> frozenset[str]:
    return frozenset(str(parent) for name in _tracked() for parent in PurePosixPath(name).parents)


def _documents() -> list[str]:
    return sorted(
        name
        for name in _tracked()
        if name.endswith(".md") and not name.startswith("docs/superpowers/")
    )


@cache
def _text(name: str) -> str:
    return (_ROOT / name).read_text(encoding="utf-8")


def _without_fences(text: str) -> str:
    """The text with an empty line for each line of a code block."""
    lines = []
    fence = ""
    for line in text.splitlines():
        found = _FENCE.match(line.lstrip() if fence else line)
        if not fence and found:
            fence = found[1]
            lines.append("")
        elif fence:
            if found and found[1].startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            lines.append("")
        else:
            lines.append(line)
    return "\n".join(lines)


def _targets(text: str) -> Iterator[str]:
    prose = _CODE.sub("code", _without_fences(text))
    for link in _INLINE.finditer(prose):
        yield link[1].strip("<>")
    for tag in _TAG.finditer(prose):
        yield tag[1][1:-1]
    defined = {name.lower(): target for name, target in _DEFINITION.findall(prose)}
    yield from defined.values()
    for reference in _REFERENCE.finditer(prose):
        if reference[1].lower() not in defined:
            yield f"[{reference[1]}]"  # leads nowhere: the page shows the brackets


def _anchor(heading: str) -> str:
    """What GitHub makes of a heading: the shown text in small letters, without punctuation, with
    a hyphen for each blank."""
    pieces = []
    for index, piece in enumerate(re.split(r"`+([^`]+)`+", heading)):
        if index % 2 == 0:  # outside of code
            piece = re.sub(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", piece)
            piece = re.sub(r"<[^>]+>", "", piece)
            piece = re.sub(r"(?<!\w)_+(\S(?:.*?\S)?)_+(?!\w)", r"\1", piece)
        pieces.append(piece)
    return re.sub(r"[^\w\- ]", "", "".join(pieces).strip().lower()).replace(" ", "-")


def _anchors(text: str) -> set[str]:
    lines = _without_fences(text).split("\n")
    headings = []
    for index, line in enumerate(lines):
        if found := _HEADING.match(line):
            headings.append(found[1])
        elif index and _UNDERLINE.match(line) and not _NO_PARAGRAPH.match(lines[index - 1]):
            headings.append(lines[index - 1])
    anchors: set[str] = set()
    for heading in headings:
        anchor = first = _anchor(heading)
        count = 0
        while anchor in anchors:
            count += 1
            anchor = f"{first}-{count}"
        anchors.add(anchor)
    return anchors | set(re.findall(r"<a\s+(?:id|name)=\"([^\"]+)\"", "\n".join(lines)))


def _mistake(document: str, target: str) -> str | None:
    if _ELSEWHERE.match(target):
        return None
    if target.startswith("["):
        return "is defined nowhere"
    path, _, anchor = target.partition("#")
    folder = PurePosixPath(document).parent
    name = normpath(str(folder / unquote(path))) if path else document
    if path.startswith("/") or name.startswith(".."):
        return "leads out of the repository"
    if name not in _tracked() and name not in _tracked_folders():
        return "leads to no file that git tracks"
    if name.split("/")[0] in ("internal", "cmd"):
        return "leads to the Go server, which will be removed"
    if not name.endswith(".md") and name in _tracked() and (lines := _LINES.fullmatch(anchor)):
        there = int(lines[2] or lines[1]) <= len(_text(name).splitlines())
        return None if there else "leads to no line"
    if anchor and not (name.endswith(".md") and unquote(anchor) in _anchors(_text(name))):
        return "leads to no heading"
    return None


def test_every_link_leads_somewhere() -> None:
    mistakes = [
        f"{document}: {target} {mistake}"
        for document in _documents()
        for target in _targets(_text(document))
        if (mistake := _mistake(document, target))
    ]
    assert not mistakes, "\n" + "\n".join(mistakes)


def _is_history(document: str) -> bool:
    return any(PurePosixPath(document).match(pattern) for pattern in _HISTORIES)


def test_only_a_history_names_a_file_of_the_go_server() -> None:
    named = [
        f"{document}:{number}: {path[0]}"
        for document in _documents()
        if not _is_history(document)
        for number, line in enumerate(_text(document).splitlines(), 1)
        for path in _GO_PATH.finditer(line)
    ]
    assert not named, "\n" + "\n".join(named)


def test_a_history_says_where_the_files_of_the_go_server_are() -> None:
    silent = [
        document
        for document in _documents()
        if _is_history(document)
        and _GO_PATH.search(_text(document))
        and _GO_NOTE not in " ".join(_text(document)[:1500].replace("\n> ", "\n").split())
    ]
    assert not silent, "\n" + "\n".join(silent)


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Status", "status"),
        ("`Main.feu`: what it *does*, and why", "mainfeu-what-it-does-and-why"),
        ("The call `foo_bar` -- twice", "the-call-foo_bar----twice"),
        ("A [link](to/a/file.md) in it", "a-link-in-it"),
        ("_Leaning_ PLAY_NOW", "leaning-play_now"),
        ("0x6C.2 → the reply", "0x6c2--the-reply"),
    ],
)
def test_an_anchor_is_made_as_on_github(heading: str, anchor: str) -> None:
    assert _anchor(heading) == anchor


def test_the_headings_of_a_text_are_found() -> None:
    text = "# One\n\n```\n# not one\n```\n\n## One ##\n\nTwo\n---\n\n| a |\n---\n\n# One-1\n"
    assert _anchors(text) == {"one", "one-1", "two", "one-1-1"}


def test_the_links_of_a_text_are_found() -> None:
    text = (
        '[a](b.md) ![c](d.png "title") [`e`](<f g.md#h>)\n[over two\nlines](i.md) `[no](x.md)`\n'
        "\n```\n[no](x.md)\n```\n[j][k] [l][m]\n\n[k]: n.md\n"
        "[o](p.md 'title') <a href=\"q.md\">q</a> <img alt='' src='r.png'>\n"
    )
    assert list(_targets(text)) == [
        *("b.md", "d.png", "f g.md#h", "i.md", "p.md"),
        *("q.md", "r.png", "n.md", "[m]"),
    ]


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ("see `internal/rmc/x.go`", "internal/rmc/x.go"),
        ("see `internal\\rmc`", "internal\\rmc"),
        ("all of `internal/`", "internal/"),
        ("../cmd/tools", "../cmd/tools"),
        ("the tables `internal` and `cmd`", None),
        ("src/internal/x", None),
    ],
)
def test_a_path_of_the_go_server_is_seen(text: str, path: str | None) -> None:
    found = _GO_PATH.search(text)
    assert (found[0] if found else None) == path


@pytest.mark.parametrize(
    ("target", "mistake"),
    [
        ("https://example.com/x", None),
        ("README.md#status", None),
        ("#status", None),
        ("protocol", None),
        ("../README.md", None),
        ("../src/acb/docs.py#L10", None),
        ("../src/acb/docs.py#L10-L12", None),
        ("../src/acb/docs.py#L99999", "leads to no line"),
        ("../src/acb/docs.py#main", "leads to no heading"),
        ("#no-such-heading", "leads to no heading"),
        ("no-such-file.md", "leads to no file that git tracks"),
        ("../../elsewhere.md", "leads out of the repository"),
        ("../.git/config", "leads to no file that git tracks"),
    ],
)
def test_a_wrong_link_is_seen(target: str, mistake: str | None) -> None:
    assert _mistake("docs/README.md", target) == mistake
