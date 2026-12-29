"""What the Rust linker writes down for other checkouts: out-calls and aliases.

``handoff`` splits a call that leaves the crate into the two values ``beyond``
wants apart: the crate plus module path, dotted (``serde_json``, ``acme_lib.util``),
and the item (``to_string``, ``Client.new``, ``Client.send``). A type's name is
part of the item, and Rust spells types in upper camel case and modules in snake
case, so the trailing upper-case segments of the path move over to the item.

``aliases`` are the facts a checkout that calls *into* this one cannot work out
from the cached graph alone (``Symbols.aliases``):

- ``(file, name) -> (file, qual)``: the definition a ``pub use`` in that file shows
  under ``name`` (a ``pub use m::*`` shows each definition of ``m``). A private or
  ``pub(crate)`` ``use`` is the crate's own business and is not written;
- ``(file, name) -> (file, "extern.other_crate.f")``: a ``pub use`` (or a ``pub extern
  crate``) of something another crate defines. The target is no definition here: it
  tells the reader the name is passed on, and to which crate (``redirect``);
- ``(crate root, "a.b.mod") -> (file, "mod")``: the file the module ``a::b`` lives
  in, wherever ``#[path]`` or the layout put it;
- ``(type's file, "Type.method") -> (impl's file, "Type.method")``: a method whose
  ``impl`` block sits in another file of the crate;
- ``(type's file, "Type.method") -> (trait's file, "Trait.method")``: a default
  method the type gets from a trait it implements.
"""

from __future__ import annotations

from ..symbols_model import Node
from ..symbols_out import OPAQUE
from . import rust_modules
from .rust_walk import ABSOLUTE

MAX_ALIASES = 50_000
MOD = "mod"  # a module's alias key and target: a keyword, so never a real name
MAX_SHOWN = 2_000_000
EXTERN = "extern"  # heads an alias target that is another crate's: `extern.other.f`
MAX_ITEM = 8  # the dotted parts an item may have (surface_link._ITEM)


def handoff(spec: str, name: str) -> tuple[str, str]:
    """``(crate and module path, item)`` of an outside target ``spec`` + ``name``."""
    parts = spec.split(".") if spec else []
    item = name.split(".")
    while len(parts) > 1 and parts[-1][:1].isupper():
        item.insert(0, parts.pop())
    if len(item) > MAX_ITEM or OPAQUE in item:  # too long to name: still a call out
        return ".".join(parts), OPAQUE
    return ".".join(parts), ".".join(item)


def aliases(linker) -> dict[Node, Node]:
    out: dict[Node, Node] = {}
    defs = linker.out.defs

    def add(key: Node, target: Node) -> None:
        if len(out) < MAX_ALIASES and key != target and key[1] not in defs.get(key[0], {}):
            out.setdefault(key, target)

    room = [MAX_SHOWN]  # definitions looked through for glob re-exports, in all
    for rel, shown in linker.public.items():  # only a `pub use` is another crate's to reach
        for inline, name, path in shown:
            if name == "*":
                found = rust_modules.resolve(linker.tree, rel, list(inline), path)
                if found is None or found[0] != "file" or found[2]:
                    continue
                prefix = ".".join(found[3])
                room[0] -= len(defs.get(found[1], {}))
                for qual in defs.get(found[1], {}) if room[0] > 0 else ():
                    tail = qual[len(prefix) + 1 :] if prefix else qual
                    if (not prefix or qual.startswith(prefix + ".")) and "." not in tail:
                        add((rel, ".".join([*inline, tail])), (found[1], qual))
                continue
            hit = linker._path(rel, inline, path)
            key = (rel, ".".join([*inline, name]))
            if hit is not None and hit[0] == "n":
                add(key, (hit[1], hit[2]))
            elif hit is not None and hit[1]:  # another crate's item, passed on (a facade)
                add(key, (rel, ".".join([EXTERN, *hit[1].split("."), hit[2]])))
            elif hit is None and len(crate := [s for s in path if s != ABSOLUTE]) == 1:
                if (
                    linker._outside(rel, crate[0]) and crate[0] not in rust_modules.STD
                ):  # `pub extern crate a as b`: the whole crate
                    add(key, (rel, f"{EXTERN}.{crate[0]}"))
    for root, modules in linker.tree.files.items():  # where each module of a crate lives
        for mod, file in modules.items():
            if mod and file != root:
                add((root, ".".join([*mod, MOD])), (file, MOD))
    types: dict[tuple[str, str], list[Node]] = {}  # (crate, short name) -> the type's defs
    for rel, quals in defs.items():
        for qual, (kind, _, _) in quals.items():
            if kind == "class":
                types.setdefault((linker.tree.crate[rel], qual.split(".")[-1]), []).append(
                    (rel, qual)
                )
    for crate, index in linker.methods.items():
        for short, hits in index.items():
            owner = types.get((crate, short.split(".")[0]), ())
            if len(hits) == 1 and len(owner) == 1:
                add((owner[0][0], f"{owner[0][1]}.{short.split('.')[1]}"), hits[0])
    for key, target in linker.chains.aliases():  # field types and declared results
        add(key, target)
    heads: dict[str, dict[str, list[str]]] = {}
    for (crate, short), traits in linker.of_type.items():
        owner = types.get((crate, short), ())
        if len(out) >= MAX_ALIASES:
            break
        if len(owner) != 1:
            continue
        for tfile, tqual in traits:
            if tfile not in heads:  # each file's definitions by what they belong to, once
                table = heads[tfile] = {}
                for qual in defs.get(tfile, {}):
                    table.setdefault(qual.rpartition(".")[0], []).append(qual)
            for qual in heads[tfile].get(tqual, ()):
                add((owner[0][0], f"{owner[0][1]}.{qual.rpartition('.')[2]}"), (tfile, qual))
    return out
