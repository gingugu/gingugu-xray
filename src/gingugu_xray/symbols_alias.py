"""What a Python module shows under a name it does not define, kept for other checkouts.

Inside one repo the linker follows a re-export (``pkg/__init__.py`` doing
``from .runner import go``) and an inherited ``__init__`` as it resolves each
call. A checkout that *calls into* this one cannot: it has only the cached graph.
``build`` writes down the two facts it needs (``Symbols.aliases``):

- ``(module file, name) -> (file, qual)``: the definition a from-import names;
- ``(file, "Class.__init__") -> (file, "Base.__init__")``: the constructor a class
  that defines none inherits from a repo base.
"""

from __future__ import annotations

from .symbols_model import Node

MAX_ALIASES = 50_000


def build(linker) -> dict[Node, Node]:
    out: dict[Node, Node] = {}
    for path, binds in linker.h.binds.items():
        defs = linker.out.defs.get(path, {})
        for name, bind in binds.items():
            if len(out) >= MAX_ALIASES:
                return out
            if bind[0] != "f" or name in defs:
                continue
            got = linker._export(path, name)
            if isinstance(got, tuple) and got[0] == "sym" and got[1:] != (path, name):
                out[(path, name)] = (got[1], got[2])
    for path, defs in linker.out.defs.items():
        for qual, row in defs.items():
            init = f"{qual}.__init__"
            if len(out) >= MAX_ALIASES:
                return out
            if row[0] != "class" or init in defs:
                continue
            got = linker.h.member(("sym", path, qual), "__init__")
            if isinstance(got, tuple) and got[0] == "sym" and got[1:] != (path, init):
                out[(path, init)] = (got[1], got[2])
    return out
