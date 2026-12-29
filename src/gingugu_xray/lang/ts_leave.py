"""What the TS/JS linker tells another checkout: where a call leaves, and what this
checkout shows under each exported name.

``out_of`` names a call into an npm package as ``(specifier, item)``, the two
apart (``Symbols.outs``): ``acme-lib`` and ``doIt``, never ``acme-lib.doIt``,
which ``socket.io.connect`` shows cannot be split again. Only a call through an
import or ``require`` binding whose specifier is not this repo's own counts; a
global, a relative path and an in-repo package are not calls out. The item is

- the imported name for a named import, ``default`` for a call of a default,
  namespace or ``require`` binding itself;
- the member for ``x.member()`` on such a binding (``Name.member`` on a named one);
- ``Class.method`` for a method on a value whose class the linker can name from
  an import (``const c = new Client(); c.send()``);
- ``make.return.send`` for a method on what an imported function returned
  (``const c = make(); c.send()``): the package's own graph says what ``make``
  returns.

``aliases`` writes down, per file, the definition behind every name the file
exports without defining it there (``Symbols.aliases``): a re-export, an
``export *`` barrel, ``export default``, and the members of a default object;
then every method a class inherits from a repo base it ``extends``, and the repo
class each function or method returns (``fn.return``).
The linker follows those through ``Modules.export_of`` while it links; a
checkout that calls into this one has only the cached graph.
"""

from __future__ import annotations

from ..symbols import MODULE
from ..symbols_model import Node
from ..symbols_out import RETURN
from .ts_exports import EXT, MAX_HOPS

MAX_ALIASES = 50_000
DEFAULT = "default"


def _binding(linker, rel: str, name: str) -> list | None:
    """The import binding ``name`` in ``rel`` when it names a package outside the repo."""
    bind = linker._table(rel)[0].get(name)
    if bind is None or linker.mods.target(rel, bind[2]) != EXT:
        return None
    return bind


def _item(bind: list) -> str:
    """What the binding itself stands for: a named export, else the default."""
    return bind[3] if bind[0] == "f" else DEFAULT


def out_of(linker, rel: str, rec: list) -> tuple[str, str] | None:
    """``(specifier, item)`` for a call record that lands in a package, else None."""
    caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
    if form == "s":
        return None
    found, ref, _scope = linker._typed(rel, caller, x)
    if found:  # a value: only its class, named by an import, says where it lands
        if form != "a" or ref is None or ref[0] not in ("n", "a", "c", "d"):
            return None
        bind = _binding(linker, rel, ref[1])
        if bind is None:
            return None
        if ref[0] in ("c", "d"):  # made by a call: a method on what that function returns
            made = _item(bind)
            if ref[0] == "d":
                made = ref[2] if made == DEFAULT else f"{made}.{ref[2]}"
            return bind[2], f"{made}.{RETURN}.{y}"
        cls = ref[2] if ref[0] == "a" else _item(bind)
        if ref[0] == "a" and bind[0] == "f" and bind[3] != DEFAULT:
            cls = f"{bind[3]}.{ref[2]}"
        return bind[2], f"{cls}.{y}"
    defs = linker._defs(rel)
    if any((f"{s}.{x}" if s else x) in defs for s in linker._scopes(rel, caller)):
        return None  # a definition of this file shadows the import
    bind = _binding(linker, rel, x)
    if bind is None:
        return None
    item = _item(bind)
    if form == "n":
        return bind[2], item
    return bind[2], y if item == DEFAULT else f"{item}.{y}"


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
            if name.startswith(f"{DEFAULT}."):  # a member of `export default { a, b: c }`
                found = linker._name(path, MODULE, linker._members(path).get(name[8:], ""))
                hit = found[1:] if isinstance(found, tuple) and found[0] == "sym" else None
            elif name in own and name != DEFAULT:
                continue  # defined right here: nothing to follow
            else:
                hit = linker.mods.export_of(path, name)
            if hit is not None and tuple(hit) != (path, name):
                out[(path, name)] = (hit[0], hit[1])
    for key, target in (*_inherited(linker), *_returns(linker)):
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
