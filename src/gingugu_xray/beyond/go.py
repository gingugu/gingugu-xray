"""Go: ``<import path>.<name>`` in the sibling checkout whose ``go.mod`` is that module.

A Go package is a directory of the module: the import path minus the module path
is where its files sit, and a name is defined by exactly one non-test file there
(two is a build-tag split: which one is live is not knowable, so neither is
followed). A directory with its own ``go.mod`` is another module, never the
parent's package.
"""

from __future__ import annotations

from pathlib import Path

from .. import repo_id
from ..lang import golang
from ..symbols import Symbols
from ..symbols_model import Node
from ..symbols_out import RETURN
from . import Declaring, siblings

_TEST = "_test.go"


class GoReader(Declaring):
    lang = "go"
    extensions = (".go",)

    def identity(self, root: Path) -> str | None:
        data = siblings.read(root / "go.mod")
        return golang.module_path(data) if data is not None else None

    def same(self, declared: str) -> str:
        return declared

    def _directory(self, root: Path, package: str) -> str | None:
        """Where ``package`` sits under ``root`` ("" for the module's own package);
        None when ``root`` is not its module or a nested module owns the directory."""
        module = self.identity(root)
        if module is None or not (package == module or package.startswith(module + "/")):
            return None
        rel = package[len(module) :].strip("/")
        parts = rel.split("/") if rel else []
        if any(not p or p in (".", "..") for p in parts):
            return None
        for depth in range(1, len(parts) + 1):
            if (root.joinpath(*parts[:depth]) / "go.mod").exists():
                return None
        return rel

    def holds(self, root: Path, package: str) -> bool:
        rel = self._directory(root, package)
        if rel is None:
            return False
        names = [p.name for p in repo_id.entries(root / rel) if p.name.endswith(".go")]
        return siblings.any_file(*(root / rel / n for n in names if not n.endswith(_TEST)))

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        rel = self._directory(root, spec)
        if rel is None or not name:
            return []
        made, _, method = name.partition(f".{RETURN}.")
        node = self._in_package(sym, rel, made)
        if node is None or not method:
            return [node] if node else []
        # ``New.return.Do``: the method ``Do`` of the type the function ``New`` returns,
        # which may sit in any file of the type's own package directory.
        kind = sym.aliases.get((node[0], f"{made}.{RETURN}"))
        node = (
            self._in_package(sym, kind[0].rpartition("/")[0], f"{kind[1]}.{method}")
            if kind
            else None
        )
        return [node] if node else []

    @staticmethod
    def _in_package(sym: Symbols, rel: str, name: str) -> Node | None:
        """The one definition ``name`` among the non-test files of directory ``rel``."""
        found = [
            path
            for path, defs in sym.defs.items()
            if path.endswith(".go")
            and not path.endswith(_TEST)
            and path.rpartition("/")[0] == rel
            and name in defs
        ]
        return (found[0], name) if len(found) == 1 else None

    def shown(self, spec: str, name: str) -> str:
        return f"{spec}.{name}"


READER = GoReader()
