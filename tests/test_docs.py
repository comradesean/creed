"""The protocol reference, which is generated from the classes."""

import json
from pathlib import Path

import pytest

from acb import docs
from acb.__main__ import main
from acb.builds import v1_00
from acb.messages import virgin

_ROOT = Path(__file__).parents[1]


def test_the_reference_is_current() -> None:
    text = (_ROOT / "docs" / "protocol" / "reference.md").read_text(encoding="utf-8")
    assert text == docs.render_reference(v1_00.BUILD), "run python -m acb docs"


def test_every_call_of_the_build_has_a_section() -> None:
    text = docs.render_reference(v1_00.BUILD)
    for request in v1_00.BUILD.calls:
        heading = f"### {request.__name__} (0x{request.protocol:02x} method {request.method})"
        assert heading in text
    assert text.count("\n### ") >= len(list(v1_00.BUILD.calls))


def test_the_calls_of_other_versions_come_from_the_code() -> None:
    assert v1_00.BUILD.calls.find(virgin.SendInformation.protocol, 1) is None
    other = docs.render_reference(v1_00.BUILD).split("## Calls of other versions")[1]
    assert "### SendInformation (0x76 method 1)" in other


def test_what_backs_a_call_is_said() -> None:
    assert not v1_00.BUILD.captured & v1_00.BUILD.logged
    assert v1_00.BUILD.captured | v1_00.BUILD.logged <= set(v1_00.BUILD.calls)
    assert len(v1_00.BUILD.captured) == 33


def test_open_rows_are_listed_with_and_without_a_method() -> None:
    rows = json.loads((_ROOT / v1_00.BUILD.call_list).read_text(encoding="utf-8"))
    open_rows = [row for row in rows if row["status"] == "open"]
    made_up = dict(open_rows[0], protocol="0x2a", method=99, name="MadeUp")
    table = docs.open_calls([*open_rows, made_up])
    assert table.count("protocol registered, its calls unknown") == len(open_rows)
    assert "| 99 |" in table
    assert "None" not in table


def test_check_fails_when_the_file_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "docs" / "reference.md"
    monkeypatch.setattr(docs, "REFERENCE", file)
    with pytest.raises(SystemExit) as missing:
        main(["docs", "--check"])
    assert missing.value.code != 0
    main(["docs"])
    assert b"\r" not in file.read_bytes()
    main(["docs", "--check"])
    file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
    main(["docs", "--check"])  # as git may check it out
    file.write_text("old", encoding="utf-8")
    with pytest.raises(SystemExit) as stale:
        main(["docs", "--check"])
    assert stale.value.code != 0


def test_without_the_repository_it_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docs, "ROOT", tmp_path)
    with pytest.raises(SystemExit) as refused:
        main(["docs"])
    assert "repository" in str(refused.value.code)
