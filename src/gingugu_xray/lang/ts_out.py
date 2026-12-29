"""Where a TS/JS call leaves the repo: ``(specifier, item)`` for ``Collector.leave``.

A call into an npm package is named with the two apart (``Symbols.outs``):
``acme-lib`` and ``doIt``, never ``acme-lib.doIt``, which ``socket.io.connect``
shows cannot be split again. ``item`` is a path inside the package, read by the
checkout that provides it (``beyond/typescript.py``):

- ``doIt``, ``default``: an export, or the default export, called;
- ``Client.send``: a member of an export - a method on an instance of the class;
- ``make.return.send``: a member of what the function ``make`` returns;
- ``Client.inner.run``: a member of what the field ``inner`` holds;
- any mix of those, one step per segment: ``Client.pool.return.again.return.run``.

The receiver may be a binding, a variable, a field of a repo class, ``this`` in a
class that extends a package's, or the end of a chain of any of them: each is
first described as a value (``_Value``) and the call is a last step on it. Once a
value is known to come from a package it never stops being one, so a step that
cannot be written down (an index, a path past ``MAX_PARTS``) ends as ``OPAQUE``:
handed over, counted, never followed. A value the linker cannot place at all (an
untyped parameter, a global) is not known to leave the repo and yields nothing.

Only a binding whose specifier is not this repo's own counts; a relative path and
an in-repo package are not calls out.
"""

from __future__ import annotations

from ..symbols import MODULE
from ..symbols_out import OPAQUE, RETURN
from . import ts_symbols_fields
from .ts_exports import EXT

DEFAULT = "default"
MAX_PARTS = 8  # segments an item may have (``surface_link._ITEM``)
MAX_DEPTH = 6  # how far a value is chased through variables and returns
PKG, MOD, DFLT, SYM = "pkg", "mod", "dflt", "sym"
# ("pkg", spec, item): a value inside a package; ("mod", spec): its module object (a
# namespace or ``require`` binding); ("dflt", spec): its default export; ("sym", path,
# qual): an instance of a repo class.
_Value = tuple


class TsOuts:
    def __init__(self, linker) -> None:
        self.L = linker

    # --- values -----------------------------------------------------------------------

    def _bound(self, rel: str, name: str) -> _Value | None:
        """What an import binding of a package stands for."""
        bind = self.L._table(rel)[0].get(name)
        if bind is None or self.L.mods.target(rel, bind[2]) != EXT:
            return None
        if bind[0] == "i":
            return (MOD, bind[2])
        return (DFLT, bind[2]) if bind[3] == DEFAULT else (PKG, bind[2], bind[3])

    def _name(self, rel: str, caller: str, name: str, depth: int = 0) -> _Value | None:
        """The value the bare name ``name`` holds in ``caller``."""
        found, ref, scope = self.L._typed(rel, caller, name)
        if found:
            return self._ref(rel, scope, ref, depth + 1) if ref else None
        defs = self.L._defs(rel)
        if any((f"{s}.{name}" if s else name) in defs for s in self.L._scopes(rel, caller)):
            return None  # a definition of this file shadows the import
        return self._bound(rel, name)

    def _made(self, value: _Value | None) -> _Value | None:
        """An instance of the class ``value`` names (``new X()``, ``x: X``)."""
        if value is not None and value[0] == DFLT:
            return (PKG, value[1], DEFAULT)
        return value if value is not None and value[0] == PKG else None

    def _ref(self, rel: str, scope: str, ref: tuple, depth: int) -> _Value | None:
        """The value a type reference (``ts_symbols_types``) stands for."""
        form, x, y = ref
        if depth > MAX_DEPTH:
            return None
        if form in ("n", "a"):
            named = self._bound(rel, x)
            if named is not None:
                return self._made(named if form == "n" else self._step(named, y, False, depth))
            cls = self.L._class(rel, scope, ref, 0)
            return (SYM, cls[1], cls[2]) if isinstance(cls, tuple) else None
        if form == "c":
            return self._base(rel, scope, f"{x}()", depth)
        if form in ("d", "g"):
            return self._step(self._name(rel, scope, x, depth), y, True, depth)
        if form == "e":
            cur = self._base(rel, scope, x, depth)
            for seg in y.split("."):
                cur = self._step(cur, seg.removesuffix("()"), seg.endswith("()"), depth)
            return cur
        return None

    def _base(self, rel: str, scope: str, base: str, depth: int) -> _Value | None:
        """The root of a path: ``this``, a name, or ``name()`` (also ``new name()``)."""
        if base == "this":
            cls = self.L.orm.returns._this(rel, scope)
            return (SYM, cls[1], cls[2]) if cls else None
        if not base.endswith("()"):
            return self._name(rel, scope, base, depth)
        name = base[:-2]
        if self.L._typed(rel, scope, name)[0]:
            return None
        named = self._bound(rel, name)
        if named is not None:
            item = DEFAULT if named[0] != PKG else named[2]
            return (PKG, named[1], f"{item}.{RETURN}")
        callee = self.L._name(rel, scope, name)
        if not (isinstance(callee, tuple) and callee[0] == "sym"):
            return None
        if self.L._defs(callee[1])[callee[2]][0] == "class":
            return (SYM, callee[1], callee[2])  # `new Repo()`
        return self._returned(callee[1], callee[2], depth)

    def _returned(self, path: str, qual: str, depth: int) -> _Value | None:
        """What the repo function ``qual`` is declared to return."""
        declared = self.L._table(path)[2].get(qual)
        return self._ref(path, qual, declared, depth + 1) if declared else None

    def _extends(self, path: str, qual: str, depth: int) -> _Value | None:
        """The package class a repo class's ``extends`` chain reaches, if any."""
        todo, seen = [(path, qual)], {(path, qual)}
        while todo and len(seen) <= ts_symbols_fields.MAX_BASES:
            p, q = todo.pop(0)
            for _, form, x, y in self.L.orm._bases.get((p, q), ()):
                got = self._ref(p, q.rpartition(".")[0] or MODULE, (form, x, y), depth + 1)
                if got is not None and got[0] == PKG:
                    return got
                if got is not None and got[0] == SYM and got[1:] not in seen:
                    seen.add(got[1:])
                    todo.append(got[1:])
        return None

    def _step(self, value: _Value | None, name: str, call: bool, depth: int) -> _Value | None:
        """``value.name`` (a field) or what ``value.name()`` returns."""
        if value is None or depth > MAX_DEPTH:
            return None
        tail = f".{RETURN}" if call else ""
        if value[0] == PKG:
            return (PKG, value[1], f"{value[2]}.{name}{tail}")
        if value[0] in (MOD, DFLT):
            return (PKG, value[1], f"{name}{tail}")
        path, qual = value[1], value[2]
        if call:
            meth = ts_symbols_fields.method(self.L, path, qual, name)
            if meth is not None:
                return self._returned(meth[1], meth[2], depth)
        else:
            ref = self.L._table(path)[1].get((qual, name))
            if isinstance(ref, tuple):
                return self._ref(path, qual, ref, depth + 1)
        return self._step(self._extends(path, qual, depth), name, call, depth + 1)

    # --- calls ------------------------------------------------------------------------

    @staticmethod
    def _out(spec: str, item: str) -> tuple[str, str]:
        ok = len(item) <= 200 and item.count(".") < MAX_PARTS
        return spec, item if ok else OPAQUE

    def _method(self, value: _Value | None, name: str) -> tuple[str, str] | None:
        """The call ``value.name()``; None when it stays in the repo or is unknown."""
        if value is None:
            return None
        if value[0] == PKG:
            return self._out(value[1], f"{value[2]}.{name}")
        if value[0] in (MOD, DFLT):
            return self._out(value[1], name)
        if ts_symbols_fields.method(self.L, value[1], value[2], name) is not None:
            return None  # the repo's own method
        return self._method(self._extends(value[1], value[2], 0), name)

    def call(self, rel: str, rec: list) -> tuple[str, str] | None:
        """A ``calls`` record: ``x()``, ``x.y()`` or ``this.y()``."""
        caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
        if form == "s":
            return self._method((SYM, rel, x), y)
        if form == "a":
            return self._method(self._name(rel, caller, x), y)
        if self.L._typed(rel, caller, x)[0]:
            return None
        value = self._name(rel, caller, x)
        if value is None:
            return None
        return value[1], (value[2] if value[0] == PKG else DEFAULT)

    def chain(self, rel: str, rec: list) -> tuple[str, str] | None:
        """A ``chains`` record: ``x.f.m()``, ``this.f.m()``, a longer path, or a shape
        the walk could not read at all (form "o": only its root is known)."""
        caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
        if form == "o":
            root = (SYM, rel, x) if y == "this" else self._name(rel, caller, x)
            if root is not None and root[0] == SYM:
                root = self._extends(root[1], root[2], 0)
            return (root[1], OPAQUE) if root is not None else None
        if form == "t":
            base, segs = (SYM, rel, x), y.split(".")
        elif form == "f":
            base, segs = self._name(rel, caller, x), y.split(".")
        elif form == "e":
            base, segs = self._base(rel, caller, x, 0), y.split(".")
        else:
            return None
        for seg in segs[:-1]:
            base = self._step(base, seg.removesuffix("()"), seg.endswith("()"), 0)
        return self._method(base, segs[-1].removesuffix("()"))
