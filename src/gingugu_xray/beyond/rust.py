"""Rust: ``acme_lib::util::go`` in a sibling checkout that is the ``acme-lib`` crate.

An out-call carries the crate and module path, dotted (``acme_lib.util``), and the
item (``go``, ``Client.new``). The sibling is the crate when the ``[package]`` of
its root ``Cargo.toml`` has that name (``-`` and ``_`` are one letter) and its
library root exists. A dependency renamed in the caller's manifest
(``alias = { package = "real-name" }``) is looked for under its real name.

Not followed, and counted so: a sibling whose root manifest is a workspace with
no ``[package]`` (its member crates have no single identity to match); a module
reached through a ``#[path]`` attribute; a method on a value made by a function of
the other crate, whose type the caller cannot name.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from .. import dep_scan
from ..symbols import Symbols
from ..symbols_model import Node
from . import Declaring, siblings

MAX_HOPS = 4  # re-exports followed


class RustReader(Declaring):
    lang = "rust"
    extensions = (".rs",)

    def declares(self, declared: list, package: str) -> str | None:
        found = dep_scan.match(self.lang, package, declared)
        if found is None:
            return None
        renamed = found.spec.startswith("package:")
        return found.spec.split(" ", 1)[0].removeprefix("package:") if renamed else found.name

    def identity(self, root: Path) -> str | None:
        name = siblings.table(siblings.toml(root / "Cargo.toml"), "package", "name")
        return self.same(name) if isinstance(name, str) and name.strip() else None

    def same(self, declared: str) -> str:
        return declared.strip().replace("-", "_").lower()

    @staticmethod
    def _lib(root: Path) -> str:
        path = siblings.table(siblings.toml(root / "Cargo.toml"), "lib", "path")
        ok = isinstance(path, str) and path and not path.startswith("/") and ".." not in path
        return path.replace("\\", "/") if ok else "src/lib.rs"

    def holds(self, root: Path, package: str) -> bool:
        return siblings.any_file(root / self._lib(root))

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        lib = self._lib(root)
        if not name or lib not in sym.defs:
            return []
        file, inline, is_root = lib, [], True
        for seg in spec.split(".")[1:]:  # past the crate: the module path
            if not inline:
                here = PurePosixPath(file)
                parent = "" if str(here.parent) == "." else str(here.parent)
                own = is_root or here.name == "mod.rs"
                folder = parent if own else "/".join(p for p in (parent, here.stem) if p)
                stem = f"{folder}/{seg}" if folder else seg
                child = next((c for c in (f"{stem}.rs", f"{stem}/mod.rs") if c in sym.defs), None)
                if child is not None:
                    file, is_root = child, False
                    continue
            inline.append(seg)  # an inline module: part of the definition's name
        node = self._definition(sym, file, ".".join([*inline, name]))
        return [node] if node else []

    @staticmethod
    def _definition(sym: Symbols, path: str, qual: str) -> Node | None:
        """The function or method ``qual`` names in ``path``. ``qual`` is read a part at
        a time, each through what the checkout wrote down for callers
        (``Symbols.aliases``): a name the module re-exports, a method whose ``impl``
        sits in another file or comes from a trait, a field's type (``Type.field``),
        and what a function returns (``fn.return``)."""
        segs = qual.split(".")
        defs = sym.defs.get(path, {})
        start = next(  # the longest leading part that is something here: inline modules
            (k for k in range(len(segs), 0, -1) if _known(sym, path, ".".join(segs[:k]))), 0
        )
        if not start:
            return None
        here = ".".join(segs[:start])
        for seg in [None, *segs[start:]]:
            here = here if seg is None else f"{here}.{seg}"
            for _ in range(MAX_HOPS):
                if here in sym.defs.get(path, {}):
                    break
                hit = sym.aliases.get((path, here))
                if hit is None:
                    return None
                path, here = hit
            else:
                return None
        row = sym.defs.get(path, defs).get(here)
        return (path, here) if row is not None and row[0] != "class" else None

    def shown(self, spec: str, name: str) -> str:
        return "::".join([*spec.split("."), *name.split(".")]) if name else spec.replace(".", "::")


def _known(sym: Symbols, path: str, qual: str) -> bool:
    return qual in sym.defs.get(path, {}) or (path, qual) in sym.aliases


READER = RustReader()
