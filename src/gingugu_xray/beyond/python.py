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
        """The definition ``qual`` names in module ``path``. With ``member``, the
        definition at the end of that member path, read left to right from it: a
        field or a module variable is the class it holds, ``return`` is what the
        callable before it returns, the last name is a method (or, for a class with
        no member, its ``__init__``)."""

        def find(at: Node) -> Node | None:  # own, re-exported or inherited
            return at if at[1] in sym.defs.get(at[0], {}) else sym.aliases.get(at)

        head, _, rest = qual.partition(".")
        node = find((path, head))
        steps = [p for p in (*rest.split("."), *member.split(".")) if p]
        for i, step in enumerate(steps):
            if node is None:
                return None
            kind = sym.defs.get(node[0], {}).get(node[1], ("",))[0]
            if step == RETURN and kind == "class":
                continue  # what calling a class returns is an object of it
            if step == RETURN:
                node = sym.aliases.get((node[0], f"{node[1]}.{RETURN}"))
            elif kind == "class":
                node = find((node[0], f"{node[1]}.{step}"))
            elif i == 0 and not rest:  # a function called, then a member of its result
                made = sym.aliases.get((node[0], f"{node[1]}.{RETURN}"))
                node = find((made[0], f"{made[1]}.{step}")) if made else None
            else:
                return None
        if node is None:
            return None
        if sym.defs.get(node[0], {}).get(node[1], ("",))[0] == "class":
            return find((node[0], f"{node[1]}.__init__"))  # calling a class runs its __init__
        return node

    def shown(self, spec: str, name: str) -> str:
        return f"{spec} -> {name}" if name else spec


READER = PythonReader()
