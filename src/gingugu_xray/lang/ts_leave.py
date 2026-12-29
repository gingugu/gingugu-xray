"""What a TS/JS checkout shows another one under each name: ``Symbols.aliases``.

The linker follows a re-export through ``Modules.export_of`` while it links; a
checkout that calls into this one has only the cached graph. ``aliases`` writes
down what it needs (where a call leaves the repo is ``ts_out``):

- ``(file, name) -> (file, qual)``: the definition behind a name the file exports
  without defining it there - a re-export, an ``export *`` barrel, an imported name
  exported again, ``export default``, a member of a default object, a CommonJS
  export, and every name under ``export * as ns`` (as ``ns.name``);
- ``(file, "Child.m") -> (file, "Base.m")``: a method a class inherits from a repo
  base it ``extends``;
- ``(file, "fn.return") -> (file, "Class")``: the repo class a function or method
  returns;
- ``(file, "Class.field") -> (file, "FieldClass")``: the repo class a field holds.
"""

from __future__ import annotations

from ..symbols import MODULE
from ..symbols_model import Node
from ..symbols_out import RETURN
from .ts_exports import EXT, MAX_HOPS

MAX_ALIASES = 50_000
DEFAULT = "default"
STAR = ".*"  # the tail of an `export * as ns` record's name


def _shown(linker, path: str) -> set[str]:
    """The names a file shows: its top-level definitions, its named exports and
    whatever its ``export *`` lines pass through."""
    names = {q for q in linker.mods.defs.get(path, ()) if "." not in q}
    names |= {e[0] for e in linker.mods.exports.get(path, ()) if "." not in e[0] and e[0] != "*"}
    return names | _names(linker, path)


def _names(linker, path: str) -> set[str]:
    """Every name ``path`` shows through its ``export *`` lines: the top-level
    definitions and named exports of the files they lead to."""
    names: set[str] = set()
    seen, stack = {path}, [(path, 0)]
    while stack:
        file, hops = stack.pop()
        for exported, spec, _orig in linker.mods.exports.get(file, ()):
            if exported != "*" or not spec or hops >= MAX_HOPS:
                continue
            nxt = linker.mods.target(file, spec)
            if nxt is None or nxt == EXT or nxt in seen:
                continue
            seen.add(nxt)
            stack.append((nxt, hops + 1))
            names.update(q for q in linker.mods.defs.get(nxt, ()) if "." not in q)
            names.update(
                e[0] for e in linker.mods.exports.get(nxt, ()) if e[0] != "*" and "." not in e[0]
            )
    names.discard(DEFAULT)  # `export *` never carries a default
    return names


def aliases(linker) -> dict[Node, Node]:
    out: dict[Node, Node] = {}
    for path, records in linker.mods.exports.items():
        own = linker.mods.defs.get(path, ())
        wanted = {e[0] for e in records if e[0] != "*"} | _names(linker, path)
        for name in sorted(wanted):
            if len(out) >= MAX_ALIASES:
                return out
            if name.endswith(STAR):  # `export * as ns from "./m"`: m's names, as ns.name
                spec = next(e[1] for e in records if e[0] == name)
                nxt = linker.mods.target(path, spec)
                for inner in sorted(_shown(linker, nxt)) if nxt and nxt != EXT else ():
                    hit = linker.mods.export_of(nxt, inner)
                    if hit is not None:
                        out[(path, f"{name[:-2]}.{inner}")] = (hit[0], hit[1])
                continue
            if name.startswith(f"{DEFAULT}."):  # a member of `export default { a, b: c }`
                found = linker._name(path, MODULE, linker._members(path).get(name[8:], ""))
                hit = found[1:] if isinstance(found, tuple) and found[0] == "sym" else None
            elif name in own and name != DEFAULT:
                continue  # defined right here: nothing to follow
            else:
                hit = linker.mods.export_of(path, name)
            if hit is not None and tuple(hit) != (path, name):
                out[(path, name)] = (hit[0], hit[1])
    for key, target in (*_inherited(linker), *_returns(linker), *_fields(linker)):
        if len(out) >= MAX_ALIASES:
            break
        out.setdefault(key, target)
    return out


def _inherited(linker):
    """``(file, "Child.m") -> (file, "Base.m")`` for each method a class does not define."""
    for (path, cls), bases in linker.orm._bases.items():
        own = linker._defs(path)
        seen, todo = {(path, cls)}, list(bases)
        while todo and len(seen) <= MAX_HOPS:
            _, form, x, y = todo.pop(0)
            base = linker._class(path, MODULE, (form, x, y), 0)
            if not (isinstance(base, tuple) and base[0] == "sym") or base[1:] in seen:
                continue
            seen.add(base[1:])
            prefix = f"{base[2]}."
            for member in linker._defs(base[1]):
                name = member[len(prefix) :]
                if member.startswith(prefix) and "." not in name and f"{cls}.{name}" not in own:
                    yield (path, f"{cls}.{name}"), (base[1], member)
            todo.extend(linker.orm._bases.get(base[1:], ()))


def _returns(linker):
    """``(file, "fn.return") -> (file, "Class")``: the repo class a function returns."""
    for path in list(linker.mods.defs):
        for qual, row in linker._defs(path).items():
            if row[0] == "class":
                continue
            made = linker.orm.returns._declared(path, qual)
            if isinstance(made, tuple) and made[0] == "sym":
                yield (path, f"{qual}.{RETURN}"), (made[1], made[2])


def _fields(linker):
    """``(file, "Class.field") -> (file, "FieldClass")``: the repo class a field holds."""
    for path, raw in linker.raws.items():
        defs = linker._defs(path)
        for scope, var, *ref in raw["types"]:
            if defs.get(scope, ("",))[0] != "class" or not var.isidentifier():
                continue
            held = linker._class(path, scope, tuple(ref), 0)
            if isinstance(held, tuple) and held[0] == "sym":
                yield (path, f"{scope}.{var}"), (held[1], held[2])
