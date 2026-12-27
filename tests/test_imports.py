"""Each package imports only from the packages that it may use."""

import ast
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[1] / "src" / "acb"

MAY_USE: dict[str, set[str]] = {
    "wire": set(),
    "prudp": {"wire"},
    "rmc": {"wire"},
    "messages": {"wire", "rmc"},
    "builds": {"rmc", "messages"},
    "game": {"builds", "messages"},
    "services": {"rmc", "messages", "builds", "game", "storage", "formats"},
    "storage": set(),
    "web": {"game", "storage", "formats"},
    "formats": set(),
    "overlay": {"formats"},
    "capture": {"prudp", "rmc", "wire"},
}
# "everything except services"
MAY_USE["sim"] = set(MAY_USE) - {"services"} | {"app", "config", "docs"}
# The command line stands above all of them.
MAY_USE["commands"] = {path.stem for path in SOURCE.iterdir()}
# "every package may use it"
for _package in MAY_USE.values():
    _package.add("log")
MAY_USE["log"] = set()


def _used(source: str, module: tuple[str, ...]) -> set[str]:
    """The parts of `acb` that the module named by `module` imports."""
    targets: list[tuple[str, ...]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets += [tuple(alias.name.split(".")) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = module[: -node.level] if node.level else ()
            target = base + tuple(node.module.split(".") if node.module else ())
            if target == ("acb",):
                targets += [("acb", alias.name) for alias in node.names]
            else:
                targets.append(target)
    return {target[1] for target in targets if target[0] == "acb" and len(target) > 1}


def test_may_use_table() -> None:
    packages = sorted(path.parent for path in SOURCE.glob("*/__init__.py"))
    assert packages
    wrong = []
    for package in packages:
        assert package.name in MAY_USE, f"{package.name} is not in the design's table"
        for path in sorted(package.rglob("*.py")):
            module = ("acb", *path.relative_to(SOURCE).with_suffix("").parts)
            used = _used(path.read_text(encoding="utf-8"), module)
            for other in sorted(used - MAY_USE[package.name] - {package.name}):
                wrong.append(f"{'.'.join(module)} may not use {other}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize(
    "source",
    [
        "import acb.game.session",
        "from acb import game",
        "from acb.game.session import Session",
        "from .. import game",
        "from ..game import session",
        "def f():\n    from acb import game",
    ],
)
def test_every_form_of_import_is_seen(source: str) -> None:
    assert _used(source, ("acb", "wire", "fields")) == {"game"}


def test_other_imports_are_ignored() -> None:
    assert _used("import struct\nfrom . import errors", ("acb", "wire", "fields")) == {"wire"}
