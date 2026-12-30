"""The resolution half of the Rust symbol graph: every file's records in, call edges out.

A call resolves only through what static reading can prove:

- a path (``a::b::f``, ``Type::new``, ``crate::m::f``, ``super::f``) through the
  crate's module tree, the file's ``use`` declarations (globs and re-exports too,
  a few levels deep) and the other crates of the repo;
- a bare name defined in the caller's module, or brought in by a ``use``;
- a method on ``self``, or on a value whose type is named in scope - a parameter,
  an annotated ``let``, a struct literal, or the declared result of the function
  that made it - to that type's method, wherever in the crate its ``impl`` sits;
- a method on a trait (``dyn Trait``, ``impl Trait``, ``self`` in a default method)
  to every type in the repo that implements it (``Symbols.virtual``).

**A lower bound, by construction.** Every call is counted resolved, external
(the standard library, a dependency, a prelude name) or unresolved, never
guessed: a generic's method, a closure, a value typed by inference stay unresolved.
"""

from __future__ import annotations

from .. import surface_catalog as cat
from .. import surface_link
from ..symbols import Symbols
from ..symbols_out import RETURN
from ..symbols_virtual import record
from ..symbols_walk import MODULE
from . import rust_modules, rust_symbols_out
from .rust_modules import PRIMITIVES, Tree
from .rust_symbols_recv import Chains

_PRELUDE = frozenset(
    "Some None Ok Err Box Vec String Option Result drop panic todo unreachable assert "
    "Default Clone Into From ToString ToOwned Iterator Send Sync Sized".split()
)
_MAKERS = frozenset("new default from with_capacity open create connect builder bind".split())
MAX_HOPS = 4  # re-exports followed
# glob imports and `pub use` rows kept for one file, glob lookups for one link
MAX_GLOBS, MAX_PUBLIC, MAX_GLOB_LOOKUPS = 64, 1000, 2_000_000
Hit = tuple[str, str, str]  # ("n", file, qual) or ("e", crate path, name)


class _Linker:
    def __init__(self, raws: dict[str, dict], tree: Tree) -> None:
        self.raws, self.tree = raws, tree
        syms = {rel: r["sym"] for rel, r in raws.items()}
        self.out = Symbols(
            defs={rel: {d[0]: (d[1], d[2], d[3]) for d in s["defs"]} for rel, s in syms.items()}
        )
        self.home = {rel: {q: tuple(i) for q, i in s["homes"]} for rel, s in syms.items()}
        self.res = {rel: dict(map(tuple, s["results"])) for rel, s in syms.items()}
        self.binds: dict[str, dict[tuple[tuple, str], list[str]]] = {}
        self.globs: dict[str, list[tuple[tuple, list[str]]]] = {}
        self._globbed, self._glob_room = {}, MAX_GLOB_LOOKUPS
        self.public: dict[str, list[tuple[tuple, str, list[str]]]] = {}  # `pub use`, by file
        self.local: dict[str, dict[tuple[str, str], list | None]] = {}
        self.methods: dict[str, dict[str, list[tuple[str, str]]]] = {}  # crate -> Type.m -> defs
        self.traits: set[tuple[str, str]] = set()
        self.impls: dict[tuple[str, str], dict[tuple[str, str, tuple], None]] = {}  # in order
        self.of_type: dict[tuple[str, str], dict[tuple[str, str], None]] = {}  # type -> its traits
        self.chains = Chains(self)
        for rel, raw in raws.items():
            binds: dict = {}
            for inline, path, alias, glob, vis in raw["uses"]:
                key = (tuple(inline), "*" if glob else alias or path[-1])
                if vis == "pub":  # what another crate may reach through this file
                    shown = self.public.setdefault(rel, [])
                    if len(shown) < MAX_PUBLIC and (key[0], key[1], path) not in shown:
                        shown.append((key[0], key[1], path))
                if glob:
                    held = self.globs.setdefault(rel, [])
                    if (tuple(inline), path) not in held and len(held) < MAX_GLOBS:
                        held.append((tuple(inline), path))
                elif alias != "_":
                    binds.setdefault(key, path)
            self.binds[rel] = binds
            local: dict = {}
            for t in syms[rel]["types"]:
                key = (t[0], t[1])
                same = key not in local or (local[key] is not None and local[key][2:] == t[2:])
                local[key] = t if same else None
            self.local[rel] = local
            index = self.methods.setdefault(tree.crate[rel], {})
            for qual, (kind, _, _) in self.out.defs[rel].items():
                if kind == "method":
                    index.setdefault(".".join(qual.split(".")[-2:]), []).append((rel, qual))
            self.traits.update((rel, q) for q, _ in syms[rel]["traits"])
        for rel, raw in raws.items():
            for trait, name, inline in raw["sym"]["impls"]:
                hit = self._path(rel, tuple(inline), trait.split("."))
                if hit is not None and hit[0] == "n" and (hit[1], hit[2]) in self.traits:
                    self.impls.setdefault((hit[1], hit[2]), {})[(rel, name, tuple(inline))] = None
                    self.of_type.setdefault((tree.crate[rel], name), {})[(hit[1], hit[2])] = None

    # --- paths --------------------------------------------------------------------------

    def _bound(self, rel: str, inline: tuple, name: str) -> tuple[tuple, list[str]] | None:
        for home in (inline, ()):
            path = self.binds[rel].get((home, name))
            if path is not None:
                return home, path
        return None

    def _path(self, rel: str, inline: tuple, segs: list[str], hops: int = 0) -> Hit | None:
        """What the path ``segs`` names for code in ``rel``'s inline module ``inline``."""
        if hops > MAX_HOPS or not segs:
            return None
        for home in dict.fromkeys((inline, ())):
            qual = ".".join([*home, *segs])
            if qual in self.out.defs[rel]:
                return ("n", rel, qual)
        bound = self._bound(rel, inline, segs[0])
        if bound is not None and bound[1] != segs:
            found = rust_modules.resolve(self.tree, rel, list(bound[0]), [*bound[1], *segs[1:]])
        elif len(segs) == 1:
            return self._glob(rel, inline, segs[0], hops)
        else:
            found = rust_modules.resolve(self.tree, rel, list(inline), segs)
        return self._landed(found, hops, rel)

    def _glob(self, rel: str, inline: tuple, name: str, hops: int) -> Hit | None:
        """A bare name a glob import brought in: asked once for each place, name and
        hop, within one link's ``MAX_GLOB_LOOKUPS``; past that it is unresolved."""
        key = (rel, inline, name, hops)  # per hop: an answer cut short is not the full one
        if key not in self._globbed:
            hit = None
            for home, path in self.globs.get(rel, ()):
                if hit is None and home in (inline, ()) and self._glob_room > 0:
                    self._glob_room -= 1
                    found = rust_modules.resolve(self.tree, rel, list(home), [*path, name])
                    hit = self._landed(found, hops, rel) if found and found[0] == "file" else None
            self._globbed[key] = hit
        hit = self._globbed[key]
        return hit if hit is not None else (("e", "", name) if name in _PRELUDE else None)

    def _outside(self, rel: str, crate: str) -> bool:
        """Whether ``crate`` is a crate ``rel`` can name: the standard library, a
        prelude type, or a dependency its package declares. Anything else at the
        head of a path is a generic parameter or a name not followed: unresolved."""
        if crate in rust_modules.STD or crate in _PRELUDE or crate in PRIMITIVES:
            return True
        pkg = self.tree.owner.get(self.tree.crate.get(rel, ""))
        return pkg is None or crate in pkg.deps

    def _landed(self, found, hops: int, rel: str) -> Hit | None:
        if found is None:
            return None
        if found[0] == "ext":
            rest = found[2]
            if not rest or not self._outside(rel, found[1]):
                return None
            return ("e", ".".join([found[1], *rest[:-1]]), rest[-1])
        _, file, rest, inl = found
        if not rest:
            return None
        qual = ".".join([*inl, *rest])
        if qual in self.out.defs[file]:
            return ("n", file, qual)
        if len(rest) >= 2:  # an impl block in another file of the crate
            hits = self.methods[self.tree.crate[file]].get(".".join(rest[-2:]), ())
            if len(hits) == 1:
                return ("n", *hits[0])
        return self._path(file, tuple(inl), rest, hops + 1)  # a re-export

    # --- types and methods ----------------------------------------------------------------

    def _inline(self, rel: str, scope: str) -> tuple:
        return self.home[rel].get(scope, ()) if scope != MODULE else ()

    def _of(self, rel: str, scope: str, rec: list) -> Hit | None:
        """The type a ``types`` record gives its variable."""
        inline = self._inline(rel, scope)
        if rec[2] == "t":
            return self._path(rel, inline, rec[3].split("."))
        if rec[2] != "c":
            return None
        segs = [*(rec[3].split(".") if rec[3] and rec[3] != rec[4] else []), rec[4]]
        return self.chains.made(self._path(rel, inline, segs))

    @staticmethod
    def outside(made: Hit) -> Hit | None:
        """The value an outside function gives back: ``Type::new()`` and its like an
        instance of ``Type``; any other function "what it returns", which only the
        crate that declares it can name (``fn.return``)."""
        if not made[1]:
            return None  # a prelude name: nothing to follow
        if made[2] in _MAKERS and made[1].rpartition(".")[2][:1].isupper():
            return ("e", made[1], "")
        return ("e", made[1], f"{made[2]}.{RETURN}")

    def _method(self, ty: Hit | None, name: str) -> Hit | None:
        if ty is None:
            return None
        if ty[0] == "e":  # the path stays the crate's; how the value was reached rides in front
            return ("e", ty[1], f"{ty[2]}.{name}".strip("."))
        _, file, qual = ty
        if f"{qual}.{name}" in self.out.defs[file]:
            return ("n", file, f"{qual}.{name}")
        crate, short = self.tree.crate[file], qual.split(".")[-1]
        hits = self.methods[crate].get(f"{short}.{name}", ())
        if len(hits) == 1:
            return ("n", *hits[0])
        for tfile, tqual in list(self.of_type.get((crate, short), ()))[:MAX_GLOBS]:  # a default
            if f"{tqual}.{name}" in self.out.defs[tfile]:
                return ("n", tfile, f"{tqual}.{name}")
        return None

    def _receiver(self, rel: str, rec: list) -> Hit | None:
        """The type of ``x`` in ``x.y()`` (form "a") or of ``self`` (form "s")."""
        if rec[1] == "s":
            return self._path(rel, self._inline(rel, rec[0]), [rec[2]])
        local = self.local[rel].get((rec[0], rec[2]))
        return self._of(rel, rec[0], local) if local is not None else None

    def implementers(self, rel: str, rec: list) -> list[tuple[str, str]] | None:
        """For a method call on a repo trait: the implementing methods; else None."""
        ty = self._receiver(rel, rec) if rec[1] in ("a", "s") else None
        if rec[1] == "s" and ty is None:  # `self` inside the trait's own default method
            ty = self._path(rel, self._inline(rel, rec[0]), [rec[0].rpartition(".")[0] or rec[2]])
        if ty is None or ty[0] != "n" or (ty[1], ty[2]) not in self.traits:
            return None
        key = ("impl", ty[1], ty[2], rec[3])  # asked once for a trait's method, not per call
        if key not in self._globbed:
            rows = list(self.impls.get((ty[1], ty[2]), ()))[:MAX_PUBLIC]
            hits = [self._method(self._path(f, inline, [name]), rec[3]) for f, name, inline in rows]
            self._globbed[key] = [(h[1], h[2]) for h in hits if h is not None and h[0] == "n"]
        return self._globbed[key]

    def call(self, rel: str, rec: list) -> Hit | None:
        caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
        inline = self._inline(rel, caller)
        if form == "n":
            if (caller, x) in self.local[rel]:
                return None  # a local or parameter called like a function: a value
            return self._path(rel, inline, [x])
        if form == "p":
            return self._path(rel, inline, [*x.split("."), y])
        if form == "a" and (caller, x) not in self.local[rel]:
            return self._path(rel, inline, [x, y])  # a handler named as `module.name`
        return self._method(self._receiver(rel, rec), y)

    def _record(self, col, rel: str, rec: list, hit: Hit | None) -> None:
        """One call, settled: an edge, a sink, a call that leaves the crate, or a count."""
        out = self.out
        if hit is None and rec[1] in ("n", "p") and (rec[3] or rec[2])[:1].isupper():
            return  # `Mode::Search(1)`, `Wrap(2)`: a variant or tuple struct built, not called
        node = (hit[1], hit[2]) if hit is not None and hit[0] == "n" else None
        spec, name = (hit[1], hit[2]) if hit is not None and hit[0] == "e" else ("", "")
        ext = f"{spec}.{name}".strip(".") if name else None
        col.call(rel, rec, node, ext)
        head = spec.partition(".")[0]
        crate = head and head not in _PRELUDE and head not in PRIMITIVES and head[:1].islower()
        if ext and crate and cat.sink("rust", ext) is None:
            # Leaves the crate and is no sink itself: handed over with the crate
            # path and the item apart, for `beyond` to follow or count.
            col.leave(rel, rec, *rust_symbols_out.handoff(spec, name))
        if node is not None:
            out.resolved += 1
            key = (rel, rec[0], *node)
            if key[:2] != key[2:]:
                out.edges[key] = out.edges.get(key, 0) + 1
        elif hit is not None:
            out.external += 1
        else:
            out.unresolved += 1

    def link(self) -> Symbols:
        out = self.out
        col = surface_link.Collector("rust", out.defs)
        for rel, raw in self.raws.items():
            sym = raw["sym"]

            def resolve(c: list, rel=rel):
                hit = self.call(rel, c)
                return (hit[1], hit[2]) if hit is not None and hit[0] == "n" else None

            col.file(rel, sym)
            for rec in sym["calls"]:
                self._record(col, rel, rec, self.call(rel, rec))
                if (impls := self.implementers(rel, rec)) is not None:
                    record(out, rel, rec[0], rec[3], impls)
            for far in sym["chains"]:  # a method on a field or on a call's result
                shaped = [far[0], "a", far[2], far[5], far[6]]
                self._record(col, rel, shaped, self.chains.resolve(rel, far))
            col.close(rel, resolve, value=_router)
        col.finish()
        out.sinks, out.entries, out.outs = col.sinks, col.entries, col.outs
        out.aliases = rust_symbols_out.aliases(self)
        return out


def _router(rel: str, scope: str, form: str, x: str, y: str):
    """The router a name stands for: the one a ``let`` in that function bound, or the
    unnamed routers the function builds (``rust_mount_walk.ROUTER``)."""
    return (rel, scope, x) if form == "n" else None


def link(raws: dict[str, dict], tree: Tree) -> Symbols:
    """Resolve every file's records (path -> the adapter's raw) against ``tree``."""
    return _Linker(raws, tree).link()
