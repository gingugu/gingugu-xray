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
        """The function or method ``qual`` names in ``path``, through what the
        module re-exports and what a type gets from another file or a trait."""
        for _ in range(MAX_HOPS):
            row = sym.defs.get(path, {}).get(qual)
            if row is not None:
                return (path, qual) if row[0] != "class" else None
            hit = sym.aliases.get((path, qual))
            if hit is not None:
                path, qual = hit
                continue
            head, _, rest = qual.partition(".")
            home = sym.aliases.get((path, head))
            if home is None or not rest:
                return None
            path, qual = home[0], f"{home[1]}.{rest}"
        return None

    def shown(self, spec: str, name: str) -> str:
        return "::".join([*spec.split("."), *name.split(".")]) if name else spec.replace(".", "::")


READER = RustReader()
