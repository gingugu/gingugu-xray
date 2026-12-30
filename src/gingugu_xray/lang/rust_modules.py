"""Where each Rust file sits: its crate and its module path, and what a path names.

A crate is a tree of modules grown from one root file. ``mod x;`` in a file hangs
``x`` under that file's module, at ``x.rs`` or ``x/mod.rs`` beside it (in the
file's own directory for a root or a ``mod.rs``, in a directory named after the
file otherwise), or wherever a literal ``#[path]`` says. A file no ``mod`` reaches
is the root of a crate of its own, so its layout still resolves.

``resolve`` answers what a path names from a given module: a file in this crate,
a file in another crate of the repo, or a crate from outside. Another crate of the
repo is one Cargo would link: the package's own library, or the library in the
folder a ``path`` dependency of that package points at (directly, or through
``[workspace.dependencies]``). A folder that merely carries a ``Cargo.toml`` with
the right name answers for nothing, and nothing in the repo is ``std``. It never
guesses: a path whose first segment is none of those is external.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .rust_cargo import Package, _join
from .rust_walk import ABSOLUTE

Mod = tuple[str, ...]
STD = frozenset({"std", "core", "alloc", "proc_macro", "test"})
# `usize::from(x)`, `char::from_u32(n)`: a primitive type's functions are the standard library's
PRIMITIVES = frozenset(
    "bool char str u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64".split()
)
_ROOT_NAMES = ("lib.rs", "main.rs", "mod.rs")
MAX_ROUNDS = 8  # path dependencies of path dependencies followed to decide who is built
MAX_MATCHES = 2_000_000  # member patterns tried against folders, for one repo
MAX_MOD_DEPTH = 64  # modules deep a file may sit


@dataclass
class Tree:
    crate: dict[str, str] = field(default_factory=dict)  # file -> its crate's root file
    mod: dict[str, Mod] = field(default_factory=dict)  # file -> module path in that crate
    files: dict[str, dict[Mod, str]] = field(default_factory=dict)  # root -> module -> file
    deps: dict[str, dict[str, str]] = field(default_factory=dict)  # package folder -> name -> lib
    edges: list[tuple[str, str]] = field(default_factory=list)  # (file, child module file)
    missing: int = 0  # `mod x;` with no file behind it
    owner: dict[str, Package] = field(default_factory=dict)  # root -> its package
    built: list[Package] = field(default_factory=list)  # the packages that stand


def _child_dir(rel: str, is_root: bool) -> str:
    path = PurePosixPath(rel)
    parent = "" if str(path.parent) == "." else str(path.parent)
    if is_root or path.name == "mod.rs":
        return parent
    return f"{parent}/{path.stem}" if parent else path.stem


def _grow(tree: Tree, raws: dict[str, dict], root: str) -> None:
    tree.crate[root], tree.mod[root] = root, ()
    table = tree.files.setdefault(root, {})
    table[()] = root
    queue = [root]
    while queue:
        rel = queue.pop()
        here, base = tree.mod[rel], _child_dir(rel, rel == root)
        for inline, name in raws[rel]["inlines"]:
            table.setdefault((*here, *inline, name), rel)
        for inline, name, attr in raws[rel]["mods"]:
            folder = "/".join([p for p in (base, *inline) if p])
            if attr:
                parent = str(PurePosixPath(rel).parent)
                found = _join("" if parent == "." else parent, attr)
                cands = [found] if found else []
            else:
                stem = f"{folder}/{name}" if folder else name
                cands = [f"{stem}.rs", f"{stem}/mod.rs"]
            child = next((c for c in cands if c in raws and c != rel), None)
            if child is None or len(here) + len(inline) >= MAX_MOD_DEPTH:
                tree.missing += 1
                continue
            tree.edges.append((rel, child))
            if child not in tree.crate:
                tree.crate[child], tree.mod[child] = root, (*here, *inline, name)
                table.setdefault(tree.mod[child], child)
                queue.append(child)


def _workspace(shared: dict, directory: str) -> tuple[dict[str, str], set[str]]:
    """The dependency table of the workspace ``directory`` is in: the nearest
    manifest at or above it that has a ``[workspace]``."""
    found = _above(shared, directory, False)
    return shared[found] if found is not None else ({}, set())


def _linked(packages: list[Package], shared: dict) -> dict[str, dict[str, str]]:
    """For each package folder: the names its code writes that are a library of this
    repo. A dependency written with ``package =`` goes by its key, any other by the
    library's own name; a name the package also takes from elsewhere stays outside."""
    at = {p.directory: p for p in packages if p.lib}
    out: dict[str, dict[str, str]] = {}
    for pkg in packages:
        ours, ours_renamed = _workspace(shared, pkg.directory)
        asked = {n: (ours[n], n in ours_renamed) for n in pkg.shared if n in ours}
        asked.update({n: (where, n in pkg.renamed) for n, where in pkg.local.items()})
        plain = set(pkg.deps) - set(asked)
        table: dict[str, str] = {}
        for name, (where, renamed) in asked.items():
            lib = at.get(where)
            called = name if renamed else (lib.name if lib is not None else name)
            if lib is not None and called not in plain and called not in STD:
                table.setdefault(called, lib.lib)
        if pkg.lib and pkg.name not in STD and pkg.name not in plain:
            table[pkg.name] = pkg.lib
        out[pkg.directory] = table
    return out


def _old(owner: Package | None, first: str | None = None) -> bool:
    """Whether a bare path may start at the crate root: the 2015 edition's rule, and
    never for a name the package declares as a dependency."""
    return owner is None or (owner.edition == "2015" and first not in owner.deps)


def _above(dirs, directory: str, strict: bool = True) -> str | None:
    """The nearest folder of ``dirs`` that holds ``directory`` (above it when ``strict``)."""
    here = directory
    while True:
        if here in dirs and not (strict and here == directory):
            return here
        if not here:
            return None
        here = here.rpartition("/")[0]


def _member(pattern: str) -> re.Pattern | None:
    """A ``members`` or ``exclude`` entry as Cargo reads it: a folder, ``*`` within one."""
    path = _join("", pattern.strip("/"))
    if not path:
        return None
    return re.compile("/".join(re.escape(p).replace(r"\*", "[^/]*") for p in path.split("/")))


def _standing(packages: list[Package], shared: dict) -> tuple[list[Package], dict]:
    """The packages Cargo would build, and the workspace tables that count. A
    package with no package above it stands: a repo may hold several builds. One
    inside another package's folder stands only when a manifest that counts names
    it: as a ``path`` dependency, or as a member of its workspace (and not under
    ``exclude``). The rest are files in the repo: they claim no source and declare
    nothing for anyone."""
    at = {p.directory: p for p in packages}
    every = set(at) | set(shared)
    standing = {d for d in at if _above(at, d) is None}
    standing |= {d for d in shared if _above(at, d, False) is None}
    room = MAX_MATCHES
    for _ in range(MAX_ROUNDS):
        named = {where for d in standing & set(at) for where in at[d].local.values()}
        for d in standing & set(shared):
            paths, _renamed, members, exclude = shared[d]
            named.update(paths.values())
            base = f"{d}/" if d else ""
            pats = [m for m in map(_member, dict.fromkeys(members)) if m is not None]
            skip = [m for m in map(_member, dict.fromkeys(exclude)) if m is not None]
            for p in sorted(every):
                tail = p[len(base) :] if p.startswith(base) and p != d else None
                room -= len(pats) + len(skip)
                if tail is None or room < 0:
                    continue
                hit = any(m.fullmatch(tail) for m in pats)
                if hit and not any(m.fullmatch(tail) for m in skip):
                    named.add(p)
        grown = standing | (named & every)
        if grown == standing:
            break
        standing = grown
    roots = {d: ws[:2] for d, ws in shared.items() if d in standing}
    return [p for p in packages if p.directory in standing], roots


def place(raws: dict[str, dict], packages: list[Package], shared: dict | None = None) -> Tree:
    """Every file's crate and module path, from the packages' roots outward.
    ``shared``: workspace folder -> ``rust_cargo.workspace_paths`` of its manifest.
    A root file belongs to the nearest package that stands above it and to no other."""
    tree = Tree()
    packages, shared = _standing(packages, shared or {})
    tree.built = packages
    tree.deps = _linked(packages, shared)
    at = {p.directory: p for p in packages}
    for pkg in sorted(packages, key=lambda p: (p.directory.count("/") + bool(p.directory))):
        for root in (pkg.lib, *pkg.programs, *pkg.side):
            if not root or _above(at, root.rpartition("/")[0], False) != pkg.directory:
                continue  # a file in another package's folder is that package's
            if root in raws and root not in tree.crate:
                tree.owner[root] = pkg
                _grow(tree, raws, root)
    rest = sorted(raws, key=lambda r: (PurePosixPath(r).name not in _ROOT_NAMES, r.count("/"), r))
    for rel in rest:
        if rel not in tree.crate:
            # A file no manifest names (a fixture, a script) is built with the package
            # whose folder holds it: that package's dependencies are its own.
            home = _above(at, rel.rpartition("/")[0], False)
            if home is not None:
                tree.owner[rel] = at[home]
            _grow(tree, raws, rel)
    return tree


def resolve(tree: Tree, rel: str, inline: list[str], path: list[str]) -> tuple | None:
    """What ``path``, written in ``rel`` inside the inline modules ``inline``, names:
    ``("file", file, rest, inline)`` - a module's file, the segments left over (the
    item) and the inline modules of that file the path went through - or
    ``("ext", crate, rest)``. None for a path that names nothing usable."""
    root = tree.crate.get(rel)
    if root is None or not path:
        return None
    table, here = tree.files[root], (*tree.mod[rel], *inline)
    first, rest = path[0], list(path[1:])
    owner = tree.owner.get(root)
    absolute = first == ABSOLUTE  # `::a::b`: a crate, or the crate root in the 2015 edition
    if absolute:
        if not rest:
            return None
        if _old(owner, rest[0]) and (rest[0],) in table and rest[0] not in STD:
            first = "crate"
        else:
            first, rest = rest[0], rest[1:]
    lib = tree.deps.get(owner.directory, {}).get(first) if owner is not None else None
    if first == "crate":
        base: Mod = ()
    elif first == "self":
        base = here
    elif first == "super":
        base = here[:-1]
        while rest and rest[0] == "super":
            base, rest = base[:-1], rest[1:]
    elif not absolute and (*here, first) in table:
        base, rest = here, list(path)
    elif lib is not None and lib != root:
        if lib not in tree.files:  # its file was claimed by another crate's `#[path]`
            return None
        root, table, base = lib, tree.files[lib], ()
    elif lib is not None:  # the crate naming itself: `use my_crate::x` in its own lib
        base = ()
    elif not absolute and (first,) in table and first not in STD and _old(owner, first):
        # 2015 edition: paths start at the root
        base, rest = (), list(path)
    else:
        return ("ext", first, rest)
    while rest and (*base, rest[0]) in table:
        base, rest = (*base, rest[0]), rest[1:]
    found = table.get(base)
    if found is None:
        return None
    # The inline modules of ``found`` the path went through: part of the item's name.
    return ("file", found, rest, base[len(tree.mod[found]) :])
