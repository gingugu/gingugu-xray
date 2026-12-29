"""Where each Rust file sits: its crate and its module path, and what a path names.

A crate is a tree of modules grown from one root file. ``mod x;`` in a file hangs
``x`` under that file's module, at ``x.rs`` or ``x/mod.rs`` beside it (in the
file's own directory for a root or a ``mod.rs``, in a directory named after the
file otherwise), or wherever a literal ``#[path]`` says. A file no ``mod`` reaches
is the root of a crate of its own, so its layout still resolves.

``resolve`` answers what a path names from a given module: a file in this crate,
a file in another crate of the repo (a library, by its import name), or a crate
from outside. It never guesses: a path whose first segment is none of those is
external.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .rust_cargo import Package, _join

Mod = tuple[str, ...]
STD = frozenset({"std", "core", "alloc", "proc_macro", "test"})
# `usize::from(x)`, `char::from_u32(n)`: a primitive type's functions are the standard library's
PRIMITIVES = frozenset(
    "bool char str u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64".split()
)
_ROOT_NAMES = ("lib.rs", "main.rs", "mod.rs")


@dataclass
class Tree:
    crate: dict[str, str] = field(default_factory=dict)  # file -> its crate's root file
    mod: dict[str, Mod] = field(default_factory=dict)  # file -> module path in that crate
    files: dict[str, dict[Mod, str]] = field(default_factory=dict)  # root -> module -> file
    libs: dict[str, str] = field(default_factory=dict)  # import name -> library root
    edges: list[tuple[str, str]] = field(default_factory=list)  # (file, child module file)
    missing: int = 0  # `mod x;` with no file behind it
    owner: dict[str, Package] = field(default_factory=dict)  # root -> its package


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
            if child is None:
                tree.missing += 1
                continue
            tree.edges.append((rel, child))
            if child not in tree.crate:
                tree.crate[child], tree.mod[child] = root, (*here, *inline, name)
                table.setdefault(tree.mod[child], child)
                queue.append(child)


def place(raws: dict[str, dict], packages: list[Package]) -> Tree:
    """Every file's crate and module path, from the packages' roots outward."""
    tree = Tree()
    for pkg in packages:
        if pkg.lib:
            tree.libs.setdefault(pkg.name, pkg.lib)
        for root in (pkg.lib, *pkg.programs, *pkg.side):
            if root and root in raws and root not in tree.crate:
                tree.owner[root] = pkg
                _grow(tree, raws, root)
    rest = sorted(raws, key=lambda r: (PurePosixPath(r).name not in _ROOT_NAMES, r.count("/"), r))
    for rel in rest:
        if rel not in tree.crate:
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
    if first == "crate":
        base: Mod = ()
    elif first == "self":
        base = here
    elif first == "super":
        base = here[:-1]
        while rest and rest[0] == "super":
            base, rest = base[:-1], rest[1:]
    elif (*here, first) in table:
        base, rest = here, list(path)
    elif first in tree.libs and tree.libs[first] != root:
        root, table, base = tree.libs[first], tree.files[tree.libs[first]], ()
    elif first in tree.libs:  # the crate naming itself: `use my_crate::x` in its own lib
        base = ()
    elif (first,) in table and first not in STD:  # 2015 edition: paths start at the root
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
