"""Go: ``<import path>.<item>`` in the sibling checkout that holds that module.

A Go package is a directory of a module: the import path minus the module path
is where its files sit, and a name is defined by exactly one non-test file there
(two is a build-tag split: which one is live is not knowable, so neither is
followed). A directory with its own ``go.mod`` is another module, never the
parent's package.

**Which checkout.** One whose ``go.mod`` - at its root or up to two folders down
(``go_mod.modules``) - names the module the caller requires. A caller's own
``replace`` or ``go.work`` outranks that, because Go resolves the import through
them: ``replace m => ../lib`` makes the checkout holding ``../lib`` the provider
whatever it calls itself, and ``replace m => other`` makes ``other`` the module
that is declared (``also_declared``, ``declares``).

**Which definition.** The item is a path of names (``go_symbols_out``), walked
with what the checkout's own linker wrote down (``go_symbols_shown``):
``Do`` a function; ``T.M`` a method, its own, promoted, or every implementer's
when ``T`` is an interface; ``New.return.M``, ``Var.M``, ``T.Field.M`` and any
mix of those steps. A name that is a type on its own (``pkg.T(x)``) is a
conversion, not a call: ``locate`` answers None and it is neither followed nor
counted.
"""

from __future__ import annotations

import os
from pathlib import Path

from .. import dep_scan, repo_id
from ..lang import golang
from ..lang.go_symbols_shown import IMPL
from ..symbols import Symbols
from ..symbols_model import Node
from ..symbols_out import OPAQUE, RETURN
from ..symbols_virtual import MAX_IMPLEMENTERS
from . import Declaring, go_mod, siblings

_TEST = "_test.go"
_DIR, _MOD = "=> dir ", "=> mod "  # how a replaced module is declared: by folder, by module
MAX_UP = 12  # folders climbed from a replace target to the checkout that holds it


def _under(name: str, module: str) -> bool:
    return name == module or name.startswith(module + "/")


def _join(folder: str, package: str, module: str) -> str | None:
    """Where ``package`` of ``module`` sits when the module sits in ``folder``."""
    parts = [p for p in (folder, package[len(module) :].strip("/")) if p]
    rel = "/".join(parts)
    return None if any(p in ("", ".", "..") for p in rel.split("/") if rel) else rel


class _Index:
    """One checkout's Go definitions and aliases by package directory."""

    def __init__(self, sym: Symbols) -> None:
        self.sym = sym
        self.defs: dict[tuple[str, str], list[str]] = {}
        for path, defs in sym.defs.items():
            if path.endswith(".go") and not path.endswith(_TEST):
                for name in defs:
                    self.defs.setdefault((path.rpartition("/")[0], name), []).append(path)
        self.aliases = {
            (path.rpartition("/")[0], name): (target[0].rpartition("/")[0], target)
            for (path, name), target in sym.aliases.items()
            if path.endswith(".go") and not path.endswith(_TEST)
        }

    def one(self, folder: str, name: str) -> Node | None:
        """The one definition ``name`` among the non-test files of ``folder``."""
        found = self.defs.get((folder, name), ())
        return (found[0], name) if len(found) == 1 else None

    def kind(self, folder: str, name: str) -> tuple[str, str] | None:
        """``(folder, type)`` the alias ``name`` of ``folder`` stands for."""
        got = self.aliases.get((folder, name))
        return (got[0], got[1][1]) if got else None

    def methods(self, at: tuple[str, str], method: str) -> list[Node]:
        """``Type.method``: its own, a promoted one, or an interface's implementers."""
        folder, name = at[0], f"{at[1]}.{method}"
        if (node := self.one(folder, name)) is not None:
            return [node]
        if (got := self.aliases.get((folder, name))) is not None:
            return [got[1]]
        found = (self.aliases.get((folder, f"{name}.{IMPL}{i}")) for i in range(MAX_IMPLEMENTERS))
        return [got[1] for got in found if got is not None]

    def walk(self, folder: str, parts: list[str]) -> list[Node] | None:
        head, at = parts[0], 1
        node = self.one(folder, head)
        if node is not None and self.sym.defs[node[0]][head][0] == "class":
            if len(parts) == 1:
                return None  # ``pkg.T(x)``: a conversion, no call at all
            cur: tuple[str, str] | None = (folder, head)
        elif node is not None:
            if len(parts) == 1:
                return [node]
            cur, at = (self.kind(folder, f"{head}.{RETURN}") if parts[1] == RETURN else None), 2
        else:
            cur = self.kind(folder, head)  # a package variable
        while cur is not None and at < len(parts):
            if at == len(parts) - 1:
                return self.methods(cur, parts[at])
            step = f"{cur[1]}.{parts[at]}"
            returned = parts[at + 1] == RETURN
            cur = self.kind(cur[0], f"{step}.{RETURN}" if returned else step)
            at += 2 if returned else 1
        return []


class GoReader(Declaring):
    lang = "go"
    extensions = (".go",)

    def __init__(self) -> None:
        self._modules: dict[str, list[tuple[str, str]]] = {}  # checkout -> (folder, module)
        self._moved: dict[str, dict[str, str]] = {}  # checkout -> module -> folder it sits in
        self._renamed: dict[str, set[str]] = {}  # module -> the modules it replaces
        # import path -> the module its caller declared it under, as of the last
        # ``declares``: the follower asks ``declares``, ``holds`` and ``locate`` in a row.
        self._wanted: dict[str, str] = {}
        self._index: tuple[Symbols, _Index] | None = None

    def reset(self) -> None:
        """Forget one repo before the next: nothing learned from a map outlives it."""
        self.__init__()

    def _held(self, root: Path) -> list[tuple[str, str]]:
        real = os.path.realpath(root)
        if real not in self._modules:
            self._modules[real] = go_mod.modules(root)
        return self._modules[real]

    def identity(self, root: Path) -> list[str]:
        return [*(m for _, m in self._held(root)), _DIR + os.path.realpath(root)]

    def same(self, declared: str) -> str:
        return declared.removeprefix(_MOD)

    def also_declared(self, root: Path) -> list[dep_scan.Declared]:
        """What the caller's ``replace`` and ``go.work`` declare on top of ``require``."""
        rows, here = [], os.path.realpath(root)
        placed = list(go_mod.replaces(root))
        for folder in go_mod.uses(root):
            data = siblings.read(root / folder / "go.mod")
            module = golang.module_path(data) if data is not None else None
            if module is not None:
                placed.append((module, folder if go_mod.is_directory(folder) else f"./{folder}"))
        for old, new in placed:
            if not go_mod.is_directory(new):
                self._renamed.setdefault(new, set()).add(old)
                rows.append(dep_scan.Declared("go", old, _MOD + new, "go.mod", 0))
                continue
            target = os.path.realpath(root / new)
            holder = self._checkout_of(target)
            if holder is None or holder == here:
                continue  # inside this repo, or in no checkout: nothing to follow
            folder = os.path.relpath(target, holder).replace(os.sep, "/")
            self._moved.setdefault(holder, {})[old] = "" if folder == "." else folder
            rows.append(dep_scan.Declared("go", old, _DIR + holder, "go.mod", 0))
        return rows

    @staticmethod
    def _checkout_of(target: str) -> str | None:
        folder = Path(target)
        for _ in range(MAX_UP):
            if repo_id.is_checkout(folder):
                return str(folder)
            if folder.parent == folder:
                break
            folder = folder.parent
        return None

    def _replaced(self, declared: list, package: str):
        rows = [d for d in declared if d.eco == "go" and d.spec.startswith("=> ")]
        hits = [d for d in rows if _under(package, d.name)]
        return max(hits, key=lambda d: len(d.name), default=None)

    def declares(self, declared: list, package: str) -> str | None:
        moved = self._replaced(declared, package)
        found = moved or dep_scan.match("go", package, declared)
        self._wanted.pop(package, None)
        if found is None:
            return None
        self._wanted[package] = found.name
        return moved.spec if moved is not None else found.name

    def group(self, package: str) -> str:
        """The module ``package`` was declared under: what ``followed`` lists it as."""
        return self._wanted.get(package, package)

    def _directory(self, root: Path, package: str) -> str | None:
        """Where ``package`` sits under ``root`` ("" for a root module's own package);
        None when ``root`` holds no module of it or a nested module owns the directory."""
        held = self._held(root)
        spots = [(m, f) for m, f in self._moved.get(os.path.realpath(root), {}).items()]
        for folder, module in held:
            spots += [(name, folder) for name in (module, *self._renamed.get(module, ()))]
        wanted = self._wanted.get(package)  # only the module the caller declared
        hits = [(m, f) for m, f in spots if _under(package, m) and wanted in (None, m)]
        if not hits:
            return None
        module, folder = max(hits, key=lambda hit: len(hit[0]))
        rel = _join(folder, package, module)
        parts = rel.split("/") if rel else []
        for n in range(1, len(parts) + 1 if rel is not None else 0):
            below = "/".join(parts[:n])
            if len(below) > len(folder) and (root / below / "go.mod").exists():
                return None  # a module of its own, not this one's package
        return rel

    def holds(self, root: Path, package: str) -> bool:
        rel = self._directory(root, package)
        if rel is None:
            return False
        names = [p.name for p in repo_id.entries(root / rel) if p.name.endswith(".go")]
        return siblings.any_file(*(root / rel / n for n in names if not n.endswith(_TEST)))

    def locate(
        self, root: Path, sym: Symbols, package: str, spec: str, name: str
    ) -> list[Node] | None:
        rel = self._directory(root, spec)
        if rel is None or not name or name == OPAQUE:
            return []
        if self._index is None or self._index[0] is not sym:
            self._index = (sym, _Index(sym))
        return self._index[1].walk(rel, name.split("."))

    def shown(self, spec: str, name: str) -> str:
        return f"{spec}.{name}"


READER = GoReader()
