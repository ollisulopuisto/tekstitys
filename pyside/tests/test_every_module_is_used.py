"""Tests of code the app does not run prove nothing about the app."""

import ast
from pathlib import Path

PYSIDE = Path(__file__).resolve().parents[1]
# Started by name, not imported: the window, the bundled command line and the
# worker the Rust core runs (all three named in tekstitys.spec).
STARTED = {"app.main", "app.cli_entry", "app.services.orukeet_worker"}


def module_name(path: Path) -> str:
    name = ".".join(path.relative_to(PYSIDE).with_suffix("").parts)
    return name.removesuffix(".__init__")


def imported_by(path: Path) -> set[str]:
    names = set()
    package = module_name(path).split(".")
    if path.name != "__init__.py":
        package = package[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*base, *([node.module] if node.module else [])])
            names |= {base, *(f"{base}.{alias.name}" for alias in node.names)}
    return names


def test_the_app_uses_every_module_it_has():
    files = [*(PYSIDE / "app").rglob("*.py"), *(PYSIDE / "src").rglob("*.py")]
    used = set().union(*(imported_by(f) for f in files))
    modules = {module_name(f) for f in files if f.name != "__init__.py"}
    unused = {m for m in modules if m.startswith("app.")} - used - STARTED
    assert not unused, "remove these with their tests, or use them"


def test_what_is_started_by_name_is_in_the_bundle():
    spec = (PYSIDE / "tekstitys.spec").read_text(encoding="utf-8")
    for module in STARTED:
        assert module.rsplit(".", 1)[1] + ".py" in spec, module
