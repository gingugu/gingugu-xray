"""What a Python module shows under a name it does not define, kept for other checkouts.

Inside one repo the linker follows a re-export (``pkg/__init__.py`` doing
``from .runner import go``), an inherited method and a declared return type as it
resolves each call. A checkout that *calls into* this one cannot: it has only the
cached graph. ``build`` writes down the facts it needs (``Symbols.aliases``):

- ``(module file, name) -> (file, qual)``: the definition a from-import names;
- ``(file, "Class.member") -> (file, "Base.member")``: a method (``__init__``
  included) a class does not define and inherits from a repo base;
- ``(file, "fn.return") -> (file, "Class")``: the repo class a function or method
  is declared to return (``-> Class``), or constructs in every ``return``.
  ``return`` is a keyword, so the key can never be a real name;
- ``(file, "Class.field") -> (file, "FieldClass")`` and ``(file, "VAR") -> (file,
  "Class")``: the repo class a field or a module-level variable holds.
"""

from __future__ import annotations

from .symbols_model import Node
from .symbols_out import MODULE, RETURN

MAX_ALIASES = 50_000


def build(linker) -> dict[Node, Node]:
    out: dict[Node, Node] = {}
    for add in (_reexports, _inherited, _returns, _held):
        for key, target in add(linker):
            if len(out) >= MAX_ALIASES:
                return out
            if key != target:
                out.setdefault(key, target)
    return out


def _reexports(linker):
    for path, binds in linker.h.binds.items():
        defs = linker.out.defs.get(path, {})
        for name, bind in binds.items():
            if bind[0] != "f" or name in defs:
                continue
            got = linker._export(path, name)
            if isinstance(got, tuple) and got[0] == "sym":
                yield (path, name), (got[1], got[2])


def _inherited(linker):
    for path, defs in linker.out.defs.items():
        for qual, row in defs.items():
            if row[0] != "class":
                continue
            for base_path, base in linker.h.mro(path, qual)[1:]:
                prefix = f"{base}."
                for member in linker.out.defs.get(base_path, {}):
                    name = member[len(prefix) :]
                    if member.startswith(prefix) and "." not in name:
                        if f"{qual}.{name}" not in defs:  # the nearest base wins (setdefault)
                            yield (path, f"{qual}.{name}"), (base_path, member)


def _returns(linker):
    for (path, fn), rec in linker.ext.rtypes.items():
        got = linker.ext.resolve(path, MODULE, rec)
        if got is not None and got[0] == "sym" and fn in linker.out.defs.get(path, {}):
            yield (path, f"{fn}.{RETURN}"), (got[1], got[2])


def _held(linker):
    """``(file, "Class.field") -> (file, "FieldClass")`` and ``(file, "VAR") -> (file,
    "Class")``: the repo class a field or a module-level variable holds."""
    for path, types in linker.h.types.items():
        defs = linker.out.defs.get(path, {})
        for (scope, name), rec in types.items():
            if scope == MODULE and name not in defs:
                got = linker.ext.resolve(path, MODULE, rec)
                key = (path, name)
            elif defs.get(scope, ("",))[0] == "class":
                got = linker.ext._field(("sym", path, scope), name)
                key = (path, f"{scope}.{name}")
            else:
                continue
            if got is not None and got[0] == "sym":
                yield key, (got[1], got[2])
