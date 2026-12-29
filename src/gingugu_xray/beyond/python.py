"""Python: ``pkg.mod.fn`` in a sibling checkout that is the ``pkg`` distribution."""

from __future__ import annotations

from pathlib import Path

from .. import dep_scan
from ..lang import is_test
from ..symbols import Symbols
from ..symbols_model import Node
from . import Declaring, siblings


def module(path: str) -> str | None:
    """``src/pkg/mod.py`` -> ``pkg.mod``; ``pkg/__init__.py`` -> ``pkg``."""
    if not path.endswith(".py"):
        return None
    parts = path[:-3].split("/")
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts and all(p.isidentifier() for p in parts) else None


class PythonReader(Declaring):
    lang = "python"
    extensions = (".py",)

    def identity(self, root: Path) -> str | None:
        data = siblings.toml(root / "pyproject.toml")
        for name in (
            siblings.table(data, "project", "name"),
            siblings.table(data, "tool", "poetry", "name"),
        ):
            if isinstance(name, str) and name.strip():
                return self.same(name.strip())
        return None

    def same(self, declared: str) -> str:
        return dep_scan.normalize(declared)

    def holds(self, root: Path, package: str) -> bool:
        return siblings.any_file(
            root / "src" / package / "__init__.py",
            root / package / "__init__.py",
            root / "src" / f"{package}.py",
            root / f"{package}.py",
        )

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        modules = {m: p for p in sym.defs if not is_test(p) and (m := module(p))}
        parts = spec.split(".")
        for cut in range(len(parts) - 1, 0, -1):  # the longest module name first
            path = modules.get(".".join(parts[:cut]))
            if path is not None:
                node = self._definition(sym, path, ".".join(parts[cut:]))
                return [node] if node else []
        return []

    @staticmethod
    def _definition(sym: Symbols, path: str, qual: str) -> Node | None:
        head, _, rest = qual.partition(".")
        home = sym.aliases.get((path, head))  # a name the module re-exports
        if head not in sym.defs.get(path, {}) and home is not None:
            path, qual = home[0], home[1] + (f".{rest}" if rest else "")
        defs = sym.defs.get(path, {})
        if qual not in defs:
            return None
        if defs[qual][0] != "class":
            return (path, qual)
        init = f"{qual}.__init__"  # calling a class runs its __init__, its own or inherited
        return (path, init) if init in defs else sym.aliases.get((path, init))

    def shown(self, spec: str, name: str) -> str:
        return spec


READER = PythonReader()
