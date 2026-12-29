"""The Rust linker's chained receivers: a method on a field, or on a call's result.

``rust_shapes_walk`` records ``make().engine.run()`` as a root and steps. Here each
step is typed from what is declared - a struct's field (``fields`` records), a
function's or method's declared result (``results``) - never from a name.

A value is ``("n", file, qual)``, a type of the repo, or ``("e", path, prefix)``, a
value of another crate: ``path`` the crate, module and type path, ``prefix`` how it
was reached from there (``""`` for an instance of the type ``path`` names,
``make.return`` for what the function ``make`` returns, ``inner`` for a field).
The linker cannot see another crate's declarations, so a step on such a value only
lengthens the prefix (``make.return.engine``), and the method at the end is handed
over whole (``make.return.engine.run``): the checkout that provides the crate has
the aliases to finish it (``rust_symbols_out.aliases``).

A chain that stops being typeable is unresolved, unless it started in another
crate: then the call still leaves the repo, and is handed over as ``OPAQUE`` so it
is counted.
"""

from __future__ import annotations

from ..symbols_out import OPAQUE, RETURN

Value = tuple[str, str, str]


class Chains:
    def __init__(self, linker) -> None:
        self.L = linker
        self.fields: dict[tuple[str, str], dict[str, str]] = {}
        for rel, raw in linker.raws.items():
            for qual, name, path in raw["sym"]["fields"]:
                self.fields.setdefault((rel, qual), {}).setdefault(name, path)

    def made(self, hit) -> Value | None:
        """The value a call that resolved to ``hit`` gives back."""
        L = self.L
        if hit is None:
            return None
        if hit[0] == "e":
            return L.outside(hit)
        result = L.res[hit[1]].get(hit[2])
        if result is None:
            return None
        return self.typed(L._path(hit[1], L.home[hit[1]].get(hit[2], ()), result.split(".")))

    @staticmethod
    def typed(hit) -> Value | None:
        """A path that names a type, as a value of that type."""
        if hit is None:
            return None
        return ("e", f"{hit[1]}.{hit[2]}".strip("."), "") if hit[0] == "e" else hit

    def _root(self, rel: str, rec: list) -> Value | None:
        L, scope, root, x, y = self.L, rec[0], rec[1], rec[2], rec[3]
        inline = L._inline(rel, scope)
        if root == "v":
            local = L.local[rel].get((scope, x))
            return L._of(rel, scope, local) if local is not None else None
        if root == "s":
            return L._path(rel, inline, [x])
        if root == "n" and (scope, x) in L.local[rel]:
            return None  # a local called like a function: a value, not a definition
        return self.made(L._path(rel, inline, [x] if root == "n" else [*x.split("."), y]))

    def _step(self, value: Value, kind: str, name: str) -> Value | None:
        L = self.L
        if value[0] == "e":
            tail = name if kind == "f" else f"{name}.{RETURN}"
            return ("e", value[1], f"{value[2]}.{tail}".strip("."))
        if kind == "m":
            return self.made(L._method(value, name))
        path = self.fields.get((value[1], value[2]), {}).get(name)
        if path is None:
            return None
        return self.typed(L._path(value[1], L.home[value[1]].get(value[2], ()), path.split(".")))

    def resolve(self, rel: str, rec: list):
        """What the chain ``rec`` calls: a linker hit, or None."""
        value = self._root(rel, rec)
        started_outside = value is not None and value[0] == "e"
        for kind, name in rec[4]:
            if value is None:
                break
            value = self._step(value, kind, name)
        if value is None:
            return None
        hit = self.L._method(value, rec[5])
        if hit is None and started_outside:
            return ("e", value[1], OPAQUE)
        return hit

    def aliases(self):
        """``(file, "Type.field") -> the field's type`` and ``(file, "fn.return") -> the
        type it returns``, for every one that is a type of this repo."""
        L = self.L
        for (rel, qual), named in self.fields.items():
            for name, path in named.items():
                hit = L._path(rel, L.home[rel].get(qual, ()), path.split("."))
                if hit is not None and hit[0] == "n":
                    yield (rel, f"{qual}.{name}"), (hit[1], hit[2])
        for rel, results in L.res.items():
            for qual, result in results.items():
                hit = L._path(rel, L.home[rel].get(qual, ()), result.split("."))
                if hit is not None and hit[0] == "n" and L.out.defs[hit[1]][hit[2]][0] == "class":
                    yield (rel, f"{qual}.{RETURN}"), (hit[1], hit[2])
