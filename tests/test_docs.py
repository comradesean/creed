"""The protocol reference, which is generated from the classes."""

import importlib.util
import json
import pkgutil
import re
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest

from acb import docs, evidence, messages
from acb.__main__ import main
from acb.builds import v1_00
from acb.messages import virgin

_ROOT = Path(__file__).parents[1]


def test_the_reference_is_current() -> None:
    text = (_ROOT / "docs" / "protocol" / "reference.md").read_text(encoding="utf-8")
    assert text == docs.render_reference(v1_00.BUILD, evidence.V1_00), "run python -m acb docs"


def test_every_call_of_the_build_has_a_section() -> None:
    text = docs.render_reference(v1_00.BUILD, evidence.V1_00)
    for request in v1_00.BUILD.calls:
        heading = f"### {request.__name__} (0x{request.protocol:02x} method {request.method})"
        assert heading in text
    assert text.count("\n### ") >= len(list(v1_00.BUILD.calls))


def test_the_calls_of_other_versions_come_from_the_code() -> None:
    assert v1_00.BUILD.calls.find(virgin.SendInformation.protocol, 1) is None
    other = docs.render_reference(v1_00.BUILD, evidence.V1_00).split("## Calls of other versions")[
        1
    ]
    assert "### SendInformation (0x76 method 1)" in other


def test_what_backs_a_call_is_said() -> None:
    assert not evidence.V1_00.captured & evidence.V1_00.logged
    assert evidence.V1_00.captured | evidence.V1_00.logged <= set(v1_00.BUILD.calls)
    assert len(evidence.V1_00.captured) == 33


def test_open_rows_are_listed_with_and_without_a_method() -> None:
    rows = json.loads((_ROOT / evidence.V1_00.call_list).read_text(encoding="utf-8"))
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


def _messages() -> list[ModuleType]:
    return [
        import_module(f"acb.messages.{info.name}")
        for info in pkgutil.iter_modules(messages.__path__)
    ]


def test_the_warnings_on_fields_and_members_are_in_the_reference() -> None:
    text = docs.render_reference(v1_00.BUILD, evidence.V1_00)
    reply = text.split("Reply: `RegisterReply`")[1].split("###")[0]
    assert "- `connection_id`: Must not be 0" in reply
    # `RegisterExReply` declares no field of its own.
    inherited = text.split("Reply: `RegisterExReply`")[1].split("###")[0]
    assert "- `connection_id`: Must not be 0" in inherited
    attributes = text.split("### SessionAttribute")[1].split("###")[0]
    assert "echo what the host last sent" in attributes
    assert "reads as 0" in attributes


def test_no_remark_of_the_source_is_left_out() -> None:
    """Counted apart from the collector: every `#:` line, and every comment behind a field or
    a member."""
    text = " ".join(docs.render_reference(v1_00.BUILD, evidence.V1_00).split())
    in_source = collected = 0
    for module in _messages():
        assert module.__file__ is not None
        source = Path(module.__file__).read_text(encoding="utf-8")
        in_source += len(re.findall(r"(?m)^ +#:", source))
        in_source += len(re.findall(r"(?m)^    \w+ = [^#\n]+ # (?!noqa|type:)", source))
        for (owner, name), lines in docs.field_remarks(module).items():
            collected += len(lines)
            assert " ".join(" ".join(lines).split()) in text, f"{owner.__name__}.{name}"
    assert in_source > 100
    assert collected == in_source


@pytest.mark.parametrize(
    "source",
    [
        "#: about nothing\nLIMIT = 1\n",
        "class A(Record):\n    x = U32(evidence='e')\n    #: after the last field\n",
        "class A(Record):\n    #: a gap\n\n    x = U32(evidence='e')\n",
        "class A(Record):\n    #: not a field\n    limit = 1\n",
        "class A(Record):\n    # a plain comment on its own\n\n    x = U32(evidence='e')\n",
    ],
)
def test_a_remark_that_belongs_to_nothing_is_refused(source: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="belongs to no field"):
        docs.field_remarks(_made_up(tmp_path, source))


def test_a_remark_is_found_above_behind_and_inside_a_field(tmp_path: Path) -> None:
    source = """\
class A(Record):
    #: above,
    #: in two lines
    x = U32(evidence="#: not a remark")  # behind
    y = U32(
        evidence="e",  # inside
    )


class B(IntEnum):
    ONE = 1  #: a member
"""
    module = _made_up(tmp_path, source)
    assert docs.field_remarks(module) == {
        (module.A, "x"): ["above,", "in two lines", "behind"],
        (module.A, "y"): ["inside"],
        (module.B, "ONE"): ["a member"],
    }


def _made_up(tmp_path: Path, source: str) -> ModuleType:
    file = tmp_path / "made_up.py"
    header = "from enum import IntEnum\nfrom acb.wire import U32, Record\n\n\n"
    file.write_text(header + source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("made_up", file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_notes_of_a_module_are_printed_once() -> None:
    text = docs.render_reference(v1_00.BUILD, evidence.V1_00)
    assert text.count("what the server may tell a client of its own accord") == 1
    assert "under REMOTE_LOG_DEVICE" in text.split("## GLOBAL_NOTIFICATION_EVENT")[1]
