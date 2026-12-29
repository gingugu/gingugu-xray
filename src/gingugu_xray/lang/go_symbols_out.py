"""The Go linker's hand-over of calls that land in another module (``beyond``).

``pkg.Do()`` on an imported package outside the repo is the plain case: the
import path and the name are both in hand. Anything else needs the type of what
the call is made on, and a type from outside the repo is exactly where the
linker's own typing stops (``_EXT``). Here such a type is kept as *where it
comes from*: ``("far", import path, item)``, the item being a path of names the
module that provides it can walk (``beyond/go.py``, with the facts
``go_symbols_shown`` writes into ``Symbols.aliases``):

- ``T``: the type itself (``var x pkg.T``, ``x *pkg.T``, ``pkg.T{}``);
- ``New.return``: what the function ``pkg.New`` returns (``c := pkg.New()``);
- ``Var``: the package variable ``pkg.Var``;
- ``<item>.Field``: a field of any of those; ``<item>.M.return``: what its
  method ``M`` returns.

A call is handed to ``Collector.leave`` as ``(import path, "<item>.Method")``:
``x.M()``, ``x.f.M()``, ``pkg.Var.M()``, ``x.a.b.M()``, ``f(..).M(..).N()``, each
through repo types (fields, declared results) until the first far one. Whether
``T`` is a struct or an interface is the providing module's to say.

The rule: follow what static reading can name, and count the rest. A value two
declarations type differently lands in whichever modules its types come from,
target unknown: ``(import path, OPAQUE)`` for each. So does an item longer than
the hand-over can carry. A catalogued sink stays a sink and is never also an out.

Not known here, and so neither followed nor counted: a call on a value whose type
no declaration names (a map or slice element, a channel receive, a type switch),
on a composite literal or a parenthesised expression, and a selector chain that
mixes calls and fields past its root.
"""

from __future__ import annotations

from .. import surface_catalog as cat
from ..symbols_out import OPAQUE, RETURN
from ..symbols_walk import MODULE

_EXT = "external"
_DEPTH = 4  # how many calls deep a value may be handed on
MAX_PARTS = 8  # names an item may hold (``surface_link._ITEM``)

Ty = tuple | None  # ("sym", package key, type) or ("far", import path, item)


class GoOuts:
    def __init__(self, linker) -> None:
        self.L = linker
        # (file, scope, var) -> every type record of a local two declarations disagree on
        self.alts: dict[tuple[str, str, str], list[list]] = {}
        for rel, raw in linker.raws.items():
            unsure = {k for k, v in linker.local[rel].items() if v is None}
            for t in raw["types"] if unsure else ():
                if (t[0], t[1]) in unsure:
                    self.alts.setdefault((rel, t[0], t[1]), []).append(t)

    # --- types ------------------------------------------------------------------------

    def _far(self, rel: str, qualifier: str, item: str) -> Ty:
        path = self.L.imports[rel].get(qualifier) if qualifier else None
        if path is None or self.L._package(rel, path) != _EXT:
            return None
        return ("far", path, item)

    def _declared(self, rel: str, k, qualifier: str, name: str) -> Ty:
        """The type ``qualifier.name`` written in ``rel`` (package ``k``) names."""
        if qualifier == "":
            return ("sym", k, name) if self.L._find(k, name) else None
        path = self.L.imports[rel].get(qualifier)
        pk = self.L._package(rel, path) if path else None
        if isinstance(pk, tuple):
            return ("sym", pk, name) if self.L._find(pk, name) else None
        return self._far(rel, qualifier, name)

    def _result(self, k, qual: str) -> Ty:
        """The declared first result of the repo function or method ``qual`` of ``k``."""
        found = self.L._find(k, qual)
        res = self.L.res[found[1]].get(qual) if found else None
        return self._declared(found[1], found[0], *res) if res else None

    def _after(self, ty: Ty, method: str) -> Ty:
        """What calling ``method`` on a value of ``ty`` returns."""
        if ty is None:
            return None
        if ty[0] == "far":
            return ("far", ty[1], f"{ty[2]}.{method}.{RETURN}")
        return self._result(ty[1], f"{ty[2]}.{method}")

    def _field(self, ty: Ty, field: str) -> Ty:
        """The type of field ``field`` of a value of ``ty``."""
        if ty is None:
            return None
        if ty[0] == "far":
            return ("far", ty[1], f"{ty[2]}.{field}")
        L, at = self.L, (ty[1], ty[2], field)
        got = L.orm.fields.get(at) or L.disp.prom.fields.get(at)
        package_of = L.key
        return self._declared(got[0], package_of[got[0]], got[1], got[2]) if got else None

    def _made(self, rel: str, caller: str, x: str, y: str, depth: int) -> Ty:
        """The type of the first result of the call ``x.y()`` / ``y()``."""
        L = self.L
        package_of = L.key
        if x == "":
            return self._result(package_of[rel], y)
        local = caller != MODULE and (caller, x) in L.local[rel]
        path = None if local else L.imports[rel].get(x)
        if path is not None:  # a package function: the repo's own declares its result here
            pk = L._package(rel, path)
            if isinstance(pk, tuple):
                return self._result(pk, y)
            return ("far", path, f"{y}.{RETURN}") if pk == _EXT else None
        return self._after(self._recv(rel, caller, x, depth + 1), y)

    def _typed(self, rel: str, caller: str, rec: list, depth: int) -> Ty:
        """The type one ``types`` record of ``rel`` gives its variable."""
        if depth > _DEPTH:
            return None
        if rec[2] == "c":
            return self._made(rel, caller, rec[3], rec[4], depth)
        if rec[2] == "k":  # ``x := f(..).m(..)``
            first, *rest = rec[4].split(".")
            ty = self._made(rel, caller, rec[3], first, depth)
            for method in rest:
                ty = self._after(ty, method)
            return ty
        package_of = self.L.key
        return self._declared(rel, package_of[rel], rec[3], rec[4]) if rec[2] == "t" else None

    def _records(self, rel: str, caller: str, x: str) -> list[tuple[str, str, list]]:
        """Every ``(file, scope, type record)`` that declares ``x`` as seen from ``caller``."""
        L = self.L
        package_of = L.key
        rec = L.local[rel].get((caller, x), 0) if caller != MODULE else 0
        if rec == 0:  # not a local: a package-level variable
            return [(h[0], MODULE, h[1]) for h in L.pvars.get(package_of[rel], {}).get(x, ())]
        if rec is None:
            return [(rel, caller, t) for t in self.alts.get((rel, caller, x), ())]
        return [(rel, caller, rec)]

    def _recv(self, rel: str, caller: str, x: str, depth: int = 0) -> Ty:
        """The type of variable ``x`` at ``caller``; None when unknown or ambiguous."""
        found = self._records(rel, caller, x)
        if not found or any(f[2][2:] != found[0][2][2:] for f in found):
            return None
        return self._typed(*found[0], depth)

    def _start(self, rel: str, caller: str, x: str, first: str) -> tuple[Ty, int]:
        """The type a selector path ``x.first...`` starts from and how many of its
        names that used up: ``x`` a variable (none), or a package (its variable ``first``)."""
        L = self.L
        local = caller != MODULE and (caller, x) in L.local[rel]
        path = None if local else L.imports[rel].get(x)
        if path is None:
            return self._recv(rel, caller, x), 0
        pk = L._package(rel, path)
        if pk == _EXT:
            return ("far", path, first), 1
        hits = L.pvars.get(pk, {}).get(first, ()) if isinstance(pk, tuple) else ()
        if not hits or any(h[1][2:] != hits[0][1][2:] for h in hits):
            return None, 1
        return self._typed(hits[0][0], MODULE, hits[0][1], 0), 1

    # --- the hand-over ----------------------------------------------------------------

    @staticmethod
    def _leave(col, rel: str, rec: list, ty: Ty, method: str) -> bool:
        if ty is None or ty[0] != "far":
            return False
        item = f"{ty[2]}.{method}"
        col.leave(rel, rec, ty[1], item if item.count(".") < MAX_PARTS else OPAQUE)
        return True

    def _unsure(self, col, rel: str, rec: list) -> None:
        """``x`` is declared with types that disagree: the call lands in whichever
        modules those come from, and which is not knowable."""
        found = self._records(rel, rec[0], rec[2])
        if len(found) < 2:
            return
        types = [self._typed(*f, 0) for f in found]
        for path in sorted({t[1] for t in types if t is not None and t[0] == "far"}):
            col.leave(rel, rec, path, OPAQUE)

    def call(self, col, rel: str, rec: list, node, ext: str | None, named: str | None) -> None:
        """A ``calls`` record: ``pkg.Do()`` into another module, or ``x.M()`` on a value
        that came from one. ``named`` is what ``Collector.call`` was given."""
        if node is not None or rec[1] != "a" or (named and cat.sink("go", named)):
            return
        if ext is not None:
            col.leave(rel, rec, self.L.imports[rel][rec[2]], rec[3])
        elif not self._leave(col, rel, rec, self._recv(rel, rec[0], rec[2]), rec[3]):
            self._unsure(col, rel, rec)

    def _path(self, col, rel: str, rec: list) -> None:
        """``x.a.b.M()``: fields from ``x`` (or from the package variable ``x.a``)."""
        names = rec[3].split(".")
        flat = [rec[0], "a", rec[2], rec[3], rec[4]]
        ty, used = self._start(rel, rec[0], rec[2], names[0])
        for field in names[used:-1]:
            ty = self._field(ty, field)
        if not self._leave(col, rel, flat, ty, names[-1]) and used == 0:
            self._unsure(col, rel, flat)

    def chain(self, col, rel: str, rec: list, named: str | None) -> None:
        """A ``chains`` record ``x.f.M()``."""
        if not named:
            self._path(col, rel, rec)

    def deeps(self, col, rel: str, raw: dict) -> None:
        """The ``deeps`` records of one file: ``x.a.b.M()`` and longer."""
        for rec in raw.get("deeps", ()):
            self._path(col, rel, rec)

    def kcall(self, col, rel: str, rec: list, named: str | None) -> None:
        """A ``kcalls`` record ``f(..).M()`` / ``x.f(..).M(..).N()``: each step typed by
        the declared result of the one before."""
        if named:
            return
        first, *middle, last = rec[3].split(".")
        ty = self._made(rel, rec[0], rec[2], first, 0)
        for method in middle:
            ty = self._after(ty, method)
        self._leave(col, rel, [rec[0], "a", rec[2], rec[3], rec[4]], ty, last)

    def aliases(self) -> dict:
        """What this checkout shows a module that calls into it (``Symbols.aliases``)."""
        from . import go_symbols_shown

        return go_symbols_shown.aliases(self.L, self)
