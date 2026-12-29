"""What a Go checkout shows a module that calls into it (``Symbols.aliases``).

Inside one repo the linker types a value step by step as it resolves each call. A
checkout that *calls into* this one has only the cached graph, and hands over a
path of names (``go_symbols_out``): ``New.return.Do``, ``Var.Field.M``,
``Runner.Run``. ``aliases`` writes down what each step needs, keyed by the file
that declares the thing and resolved to ``(file, type)`` or ``(file, definition)``:

- ``Func.return`` / ``Type.Method.return`` -> the repo type it is declared to return;
- ``Var`` -> the type of a package-level variable;
- ``Type.Field`` -> the type of a struct field;
- ``Type.Method`` -> the method a struct gets from a struct it embeds;
- ``Iface.Method.return`` -> the type an interface method is declared to return;
- ``Iface.Method.impl<N>`` -> each repo method that implements it. One key cannot
  hold several targets, so they are numbered; like the linker's own dispatch
  (``symbols_virtual.MAX_IMPLEMENTERS``), an interface with more implementers
  than the cap gets none, and the call is counted instead of half-followed.

Only what resolves inside this repo is kept: a field typed by a third module has
no row, and a call through it is counted, not followed.
"""

from __future__ import annotations

from ..symbols_alias import MAX_ALIASES
from ..symbols_model import Node
from ..symbols_out import RETURN
from ..symbols_virtual import MAX_IMPLEMENTERS
from ..symbols_walk import MODULE

IMPL = "impl"  # the numbered key suffix of an interface method's implementers


def aliases(L, outs) -> dict[Node, Node]:
    out: dict[Node, Node] = {}
    package_of = L.key

    def put(key: Node, ty) -> None:
        """``key`` -> the file and name of the repo type ``ty``."""
        found = L._find(ty[1], ty[2]) if ty is not None and ty[0] == "sym" else None
        if found is not None and len(out) < MAX_ALIASES:
            out.setdefault(key, (found[1], ty[2]))

    for rel, defs in L.out.defs.items():
        for qual, row in defs.items():
            if row[0] != "class":
                put((rel, f"{qual}.{RETURN}"), outs._result(package_of[rel], qual))
    for pkg, found in L.pvars.items():
        for var, hits in found.items():
            if not pkg[1] and all(h[1][2:] == hits[0][1][2:] for h in hits):
                put((hits[0][0], var), outs._typed(hits[0][0], MODULE, hits[0][1], 0))
    for table in (L.orm.fields, L.disp.prom.fields):
        for (pkg, struct, field), got in table.items():
            owner = L._find(pkg, struct)
            if got is not None and owner is not None:
                ty = outs._declared(got[0], package_of[got[0]], got[1], got[2])
                put((owner[1], f"{struct}.{field}"), ty)
    for ty, gained in L.disp.prom.gained.items():
        owner = L._find(ty[0], ty[1])
        for method in gained if owner is not None else ():
            node = L.disp.method(ty, method)
            if node is not None and len(out) < MAX_ALIASES:
                out.setdefault((owner[1], f"{ty[1]}.{method}"), node)
    for iface, rec in L.disp.ifaces.items():
        if rec is None or iface[0][1]:
            continue
        for method in L.disp._flatten(iface) or ():
            found = {n for t in L.disp.implementers(iface) if (n := L.disp.method(t, method))}
            for i, node in enumerate(sorted(found) if len(found) <= MAX_IMPLEMENTERS else ()):
                if len(out) < MAX_ALIASES:
                    out[(rec[0], f"{iface[1]}.{method}.{IMPL}{i}")] = node
    for rel, raw in L.raws.items():
        for name, method, qualifier, result in raw.get("ifres", ()):
            ty = outs._declared(rel, package_of[rel], qualifier, result)
            put((rel, f"{name}.{method}.{RETURN}"), ty)
    return out
