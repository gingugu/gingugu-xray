"""The Go linker's hand-over of calls that land in another module (``beyond``).

``pkg.Do()`` on an imported package outside the repo is the plain case: the
import path and the name are both in hand. A method call needs the receiver's
type first, and a type from outside the repo is exactly what the linker's own
typing stops at (``_EXT``). This keeps the import path and the type name for the
shapes static reading can prove:

- ``x.M()``: ``x`` a parameter, a local or a package variable declared with a type
  from another module (``var x pkg.T``, ``x *pkg.T``, ``pkg.T{}``), or holding the
  declared first result of a repo function or method that returns one;
- ``x.f.M()``: ``f`` a field of a repo struct, declared with such a type;
- ``f(..).M()``: ``f`` a repo function or method declared to return one.

Each is handed to ``Collector.leave`` as ``(import path, "Type.Method")``.

A value made by a function of the other module (``c := pkg.New(); c.Do()``) is
handed over as ``(import path, "New.return.Do")``: the result type is declared
in that module, whose own graph says what ``New`` returns (``aliases``).

Not known here, so not handed over: a variable of the other module
(``pkg.Var.M()``), an interface or a field
of a type from another module, a chain more than one method past its root, and
a value whose type two declarations disagree on. A catalogued sink stays a sink
and is never also an out.
"""

from __future__ import annotations

from .. import surface_catalog as cat
from ..symbols_alias import MAX_ALIASES
from ..symbols_out import RETURN
from ..symbols_walk import MODULE

_EXT = "external"
_DEPTH = 4  # how many calls deep a value may be handed on

Ty = tuple | None  # ("ext", import path, type) or ("sym", package key, type)


class GoOuts:
    def __init__(self, linker) -> None:
        self.L = linker

    def _ext(self, rel: str, qualifier: str, name: str) -> Ty:
        path = self.L.imports[rel].get(qualifier) if qualifier else None
        if path is None or self.L._package(rel, path) != _EXT:
            return None
        return ("ext", path, name)

    def _declared(self, rel: str, k, qualifier: str, name: str) -> Ty:
        """The type ``qualifier.name`` written in ``rel`` (package ``k``) names."""
        if qualifier == "":
            return ("sym", k, name) if self.L._find(k, name) else None
        path = self.L.imports[rel].get(qualifier)
        pk = self.L._package(rel, path) if path else None
        if isinstance(pk, tuple):
            return ("sym", pk, name) if self.L._find(pk, name) else None
        return self._ext(rel, qualifier, name)

    def _result(self, k, qual: str) -> Ty:
        """The declared first result of the repo function or method ``qual`` of ``k``."""
        found = self.L._find(k, qual)
        res = self.L.res[found[1]].get(qual) if found else None
        return self._declared(found[1], found[0], *res) if res else None

    def _made(self, rel: str, caller: str, x: str, y: str, depth: int) -> Ty:
        """The type of the first result of the call ``x.y()`` / ``y()``."""
        L = self.L
        package_of = L.key
        if x == "":
            return self._result(package_of[rel], y)
        path = L.imports[rel].get(x)
        if path is not None:  # a package function: the repo's own declares its result here
            pk = L._package(rel, path)
            if isinstance(pk, tuple):
                return self._result(pk, y)
            # Another module's: its result is declared there (``aliases`` below, read by
            # the checkout that provides it). Kept as "whatever ``path.y`` returns".
            return ("ret", path, y) if pk == _EXT else None
        recv = self._recv(rel, caller, x, depth + 1)
        return self._result(recv[1], f"{recv[2]}.{y}") if recv and recv[0] == "sym" else None

    def _recv(self, rel: str, caller: str, x: str, depth: int = 0) -> Ty:
        """The type of variable ``x`` at ``caller``; None when unknown or ambiguous."""
        L = self.L
        package_of = L.key
        rec = L.local[rel].get((caller, x), 0) if caller != MODULE else 0
        if rec == 0:  # not a local: a package-level variable
            hits = L.pvars.get(package_of[rel], {}).get(x)
            if not hits or any(h[1][2:] != hits[0][1][2:] for h in hits):
                return None
            rel, rec, caller = hits[0][0], hits[0][1], MODULE
        if rec is None:
            return None
        if rec[2] == "c":
            return self._made(rel, caller, rec[3], rec[4], depth) if depth <= _DEPTH else None
        if rec[2] != "t":
            return None
        return self._declared(rel, package_of[rel], rec[3], rec[4])

    @staticmethod
    def _out(ty: Ty, method: str) -> tuple[str, str] | None:
        if ty and ty[0] == "ret":  # a method on what another module's function returns
            return (ty[1], f"{ty[2]}.{RETURN}.{method}")
        return (ty[1], f"{ty[2]}.{method}") if ty and ty[0] == "ext" else None

    def aliases(self) -> dict:
        """``(file, "Func.return") -> (file, "Type")`` for every repo function or method
        whose declared first result is a repo type: what a checkout calling
        ``pkg.New().Do()`` needs to find ``Do`` (``Symbols.aliases``)."""
        L, out = self.L, {}
        package_of = L.key
        for rel, defs in L.out.defs.items():
            for qual, row in defs.items():
                ty = self._result(package_of[rel], qual) if row[0] != "class" else None
                found = L._find(ty[1], ty[2]) if ty and ty[0] == "sym" else None
                if found and len(out) < MAX_ALIASES:
                    out[(rel, f"{qual}.{RETURN}")] = (found[1], ty[2])
        return out

    # --- what the linker calls, once per record -------------------------------------

    def call(self, col, rel: str, rec: list, node, ext: str | None, named: str | None) -> None:
        """A ``calls`` record: ``pkg.Do()`` into another module, or ``x.M()`` on a value
        of a type from one. ``named`` is what ``Collector.call`` was given."""
        if node is not None or rec[1] != "a" or (named and cat.sink("go", named)):
            return
        if ext is not None:
            col.leave(rel, rec, self.L.imports[rel][rec[2]], rec[3])
        elif (got := self._out(self._recv(rel, rec[0], rec[2]), rec[3])) is not None:
            col.leave(rel, rec, *got)

    def chain(self, col, rel: str, rec: list, named: str | None) -> None:
        """A ``chains`` record ``x.f.M()``: ``f`` a repo struct's field of such a type."""
        if named:
            return
        field, _, method = rec[3].partition(".")
        recv = self._recv(rel, rec[0], rec[2])
        held = recv is not None and recv[0] == "sym"
        got = self.L.orm.fields.get((recv[1], recv[2], field)) if held else None
        ty = self._ext(got[0], got[1], got[2]) if got else None
        if (out := self._out(ty, method)) is not None:
            col.leave(rel, [rec[0], "a", rec[2], rec[3], rec[4]], *out)

    def kcall(self, col, rel: str, rec: list, named: str | None) -> None:
        """A ``kcalls`` record ``f(..).M()`` / ``x.f(..).M()``: one method past a repo
        function declared to return such a type."""
        parts = rec[3].split(".")
        if named or len(parts) != 2:
            return
        ty = self._made(rel, rec[0], rec[2], parts[0], 0)
        if (out := self._out(ty, parts[1])) is not None:
            col.leave(rel, [rec[0], "a", rec[2], rec[3], rec[4]], *out)
