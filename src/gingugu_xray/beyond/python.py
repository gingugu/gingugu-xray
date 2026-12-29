"""Python: ``pkg.mod.fn`` in a sibling checkout that is the ``pkg`` distribution."""

from __future__ import annotations

from pathlib import Path

from .. import dep_scan
from ..lang import is_test
from ..symbols import Symbols
from ..symbols_model import Node
from ..symbols_out import RETURN
from . import Declaring, memo, siblings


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
        key = ("python.modules", id(sym))
        if key not in memo:
            memo[key] = {m: p for p in sym.defs if not is_test(p) and (m := module(p))}
        modules = memo[key]
        parts = spec.split(".")
        for cut in range(len(parts) - 1, 0, -1):  # the longest module name first
            path = modules.get(".".join(parts[:cut]))
            if path is not None:
                node = self._definition(sym, path, ".".join(parts[cut:]), name)
                return [node] if node else []
        return []

    @staticmethod
    def _definition(sym: Symbols, path: str, qual: str, member: str) -> Node | None:
        """The definition ``qual`` names in module ``path``; with ``member``, that
        method of the class ``qual`` is, or of the class the function ``qual`` returns."""
        head, _, rest = qual.partition(".")
        home = sym.aliases.get((path, head))  # a name the module re-exports
        if head not in sym.defs.get(path, {}) and home is not None:
            path, qual = home[0], home[1] + (f".{rest}" if rest else "")
        row = sym.defs.get(path, {}).get(qual)
        if row is None:
            return None
        if row[0] != "class":
            if not member:
                return (path, qual)
            made = sym.aliases.get((path, f"{qual}.{RETURN}"))  # what the function returns
            if made is None:
                return None
            path, qual = made
        target = f"{qual}.{member or '__init__'}"  # calling a class runs its __init__
        return (
            (path, target) if target in sym.defs.get(path, {}) else sym.aliases.get((path, target))
        )

    def shown(self, spec: str, name: str) -> str:
        return f"{spec}().{name}" if name else spec


READER = PythonReader()
