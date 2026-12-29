"""Rust: ``acme_lib::util::go`` in a sibling checkout that is the ``acme-lib`` crate.

An out-call carries the crate and module path, dotted (``acme_lib.util``), and the
item (``go``, ``Client.new``). The sibling is the crate when the ``[package]`` of
its root ``Cargo.toml`` has that name (``-`` and ``_`` are one letter) and its
library root exists. A dependency renamed in the caller's manifest
(``alias = { package = "real-name" }``) is looked for under its real name.

A checkout that is a workspace provides each member crate (``members``: a folder,
or ``folder/*``); a name two members share is nobody's. Where each module of the
crate lives comes from the checkout's own graph (``a.b.mod`` aliases), so a
``#[path]`` module is found where the attribute put it. Only what the crate
shows - a definition, or a ``pub use`` - can be reached; a method on a value the
crate's function returned or holds in a field is finished through its
``fn.return`` and ``Type.field`` aliases.
"""

from __future__ import annotations

from pathlib import Path

from .. import dep_scan, repo_id
from ..lang.rust_cargo import _join
from ..lang.rust_symbols_out import EXTERN, MOD, handoff
from ..symbols import Symbols
from ..symbols_model import Node
from . import Declaring, memo, siblings

MAX_HOPS = 4  # re-exports followed
MAX_MEMBERS = 200  # workspace members read for one checkout


class RustReader(Declaring):
    lang = "rust"
    extensions = (".rs",)

    def declares(self, declared: list, package: str) -> str | None:
        found = dep_scan.match(self.lang, package, declared)
        if found is None:
            return None
        if not found.spec.startswith("package:"):
            return found.name
        real = found.spec.split(" ", 1)[0].removeprefix("package:")
        # `alias = { package = "real" }`: who to look for. Kept as every name some checkout
        # gave the alias, so one checkout's rename never replaces another's crate.
        memo.setdefault(("rust.real", package), set()).add(self.same(real))
        return real

    def identity(self, root: Path) -> list[str]:
        """Every crate the checkout is: its own package, and each member of its
        workspace. A name two members share is listed twice, so it is nobody's."""
        return [self.same(name) for _, name in _packages(root)]

    def same(self, declared: str) -> str:
        return declared.strip().replace("-", "_").lower()

    def _lib(self, root: Path, package: str) -> str | None:
        """The library root of the one package in ``root`` named ``package``."""
        want = {self.same(package), *memo.get(("rust.real", package), ())}
        found = [d for d, name in _packages(root) if self.same(name) in want]
        if len(found) != 1:
            return None
        path = siblings.table(siblings.toml(root / found[0] / "Cargo.toml"), "lib", "path")
        lib = _join("", path) if isinstance(path, str) else "src/lib.rs"
        if lib is None:  # a library outside its own folder: not a crate to read
            return None
        return f"{found[0]}/{lib}" if found[0] else lib

    def holds(self, root: Path, package: str) -> bool:
        lib = self._lib(root, package)
        if lib is None or not _real(root, str(Path(lib).parent)):
            return False
        return siblings.any_file(root / lib)

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        lib = self._lib(root, package)
        if not name or lib is None:
            return []
        segs = spec.split(".")[1:]  # past the crate: the module path
        file, rest = lib, segs
        for cut in range(len(segs), 0, -1):  # the longest module the crate placed in a file
            home = sym.aliases.get((lib, ".".join([*segs[:cut], MOD])))
            if home is not None and home[1] == MOD:
                file, rest = home[0], segs[cut:]
                break
        node = self._definition(sym, file, ".".join([*rest, name]))  # `rest`: inline modules
        if memo.get(("rust.passing", id(sym))):
            return [node] if isinstance(node, str) else []  # for `redirect` below
        return [node] if isinstance(node, tuple) else []

    def redirect(self, root: Path, sym: Symbols, package: str, spec: str, name: str):
        """``(spec, name)`` in another crate, when this one only passes the name on
        (``pub use other::f``, ``pub extern crate other as o``); else None."""
        memo[("rust.passing", id(sym))] = True
        try:
            found = self.locate(root, sym, package, spec, name)
        finally:
            memo.pop(("rust.passing", id(sym)), None)
        if not found or not isinstance(found[0], str):
            return None
        parts = found[0].split(".")
        return handoff(".".join(parts[:-1]), parts[-1]) if len(parts) > 1 else None

    @staticmethod
    def _definition(sym: Symbols, path: str, qual: str) -> Node | str | None:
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
                if here.startswith(f"{EXTERN}."):  # another crate's: the dotted path there
                    rest = segs[segs.index(seg) + 1 :] if seg is not None else segs[start:]
                    return ".".join([here[len(EXTERN) + 1 :], *rest])
            else:
                return None
        row = sym.defs.get(path, defs).get(here)
        return (path, here) if row is not None and row[0] != "class" else None

    def shown(self, spec: str, name: str) -> str:
        return "::".join([*spec.split("."), *name.split(".")]) if name else spec.replace(".", "::")


def _known(sym: Symbols, path: str, qual: str) -> bool:
    return qual in sym.defs.get(path, {}) or (path, qual) in sym.aliases


def _real(root: Path, folder: str) -> bool:
    """Whether ``folder`` under ``root`` is reached through no link."""
    here = root
    try:
        for part in Path(folder).parts:
            here = here / part
            if part == ".." or here.is_symlink():
                return False
        return here.is_dir()
    except OSError:
        return False


def _packages(root: Path) -> list[tuple[str, str]]:
    """``(directory, package name)`` of the package at ``root`` and of each workspace
    member: ``members`` entries are folders, or a folder and ``*`` for each one in it."""
    key = ("rust.packages", str(root))
    if key in memo:
        return memo[key]
    data = siblings.toml(root / "Cargo.toml")
    found: list[tuple[str, str]] = []
    own = siblings.table(data, "package", "name")
    if isinstance(own, str) and own.strip():
        found.append(("", own.strip()))
    members = siblings.table(data, "workspace", "members")
    skipped = siblings.table(data, "workspace", "exclude")
    skipped = (
        {e.strip("/") for e in skipped if isinstance(e, str)}
        if isinstance(skipped, list)
        else set()
    )
    folders: list[str] = []
    for entry in dict.fromkeys(
        e for e in (members if isinstance(members, list) else ()) if isinstance(e, str)
    ):
        if len(folders) >= MAX_MEMBERS:
            break
        if not isinstance(entry, str) or entry.startswith("/") or ".." in entry.split("/"):
            continue
        entry = _join("", entry.strip("/")) if "\\" not in entry else None
        if not entry:
            continue  # the root package (listed already), or no folder of this checkout
        if entry.endswith("/*"):
            base = entry[:-2]
            if not _real(root, base):
                continue
            folders += [f"{base}/{p.name}" for p in repo_id.entries(root / base) if p.is_dir()]
        elif "*" not in entry:
            folders.append(entry)
    for folder in dict.fromkeys(folders[:MAX_MEMBERS]):
        name = (
            None
            if folder in skipped or not _real(root, folder)
            else siblings.table(siblings.toml(root / folder / "Cargo.toml"), "package", "name")
        )
        if folder not in skipped and isinstance(name, str) and name.strip():
            found.append((folder, name.strip()))
    memo[key] = found
    return found


READER = RustReader()
