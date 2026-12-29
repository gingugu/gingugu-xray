"""The attack-surface map's reach beyond the repo: a call into another package.

``surface`` walks one checkout's call graph, so a handler that hands its work to
a dependency looked like a handler that reaches nothing. This follows each such
call (``Symbols.outs``) into the dependency - the copy the repo has installed
(``beyond/installed.py``), else the one sibling checkout that is that project
(``beyond/siblings.py``) - and on into what *that* calls, ``MAX_DEPTH`` deep. The
sinks reached come back as sinks of the call site in this repo, each with a note
saying where the sink really is and what the path went through.

Nothing here knows a language: ``beyond.for_path`` gives the reader for the file
a call sits in. A call into a package that was not read is counted *not
followed*, one into a package that was read to a name that is no definition
there *unresolved*, at every level, so "no sink listed" never reads as "no sink
reached". A sink this repo calls itself on the same line is never relabelled.

Every provider is untrusted input, read through the same guarded paths as any
checkout, and every call into a reader is contained: a provider that cannot be
read is a package not followed, never a failed map.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import beyond, surface, surface_flow
from .beyond import installed, redirect
from .beyond import siblings as sib
from .beyond.installed import Copy, Installed
from .beyond.report import ELSEWHERE, Beyond, text  # noqa: F401 - the map's public names
from .lang import is_test
from .symbols import Symbols
from .symbols_model import Entry, Node, Out, Sink

MAX_DEPTH = 3  # packages deep: this repo's call is 1, what that package calls is 2...
MAX_CHECKOUTS = 8  # sibling checkouts read for one map
MAX_PER_CALL = 8  # sinks one call into a package contributes, most dangerous first
MAX_PACKAGES = 200  # distinct packages looked up among the siblings
MAX_LOOSE = 2000  # calls out not resolved kept per definition
NOT_FOLLOWED, UNRESOLVED = "not_followed", "unresolved"


def enabled() -> bool:
    return os.environ.get("MEMORY_XRAY_BEYOND", "on").lower() not in ("0", "off", "false")


def hidden() -> bool:
    """``MEMORY_XRAY_BEYOND=names``: follow, but keep every sibling's folder, file
    and line out of the answer - for work whose output may be published while a
    sibling is private."""
    return os.environ.get("MEMORY_XRAY_BEYOND", "").lower() == "names"


def _package(call: Out) -> str | None:
    try:
        return package_of(call)
    except Exception:  # noqa: BLE001 - a reader that cannot name it names nothing
        return None


def package_of(call: Out) -> str | None:
    """The package an out-call lands in, as ``dep_scan`` names it; None for a
    file whose language has no reader."""
    reader = beyond.for_path(call[0])
    return reader.package(call[2]) if reader else None


class _World:
    """The installed copies and sibling checkouts one map may read, each read once."""

    def __init__(self, repo: Path, state_dir: Path, session_id: str | None) -> None:
        self.state_dir, self.session_id = state_dir, session_id
        self.siblings = sib.Siblings(repo)
        self.installed = Installed(repo)  # what the repo has installed: read before any sibling
        self.installed.siblings = self.siblings  # the only folders a local install may name
        # Keyed by the declared name too: what one checkout declares must never decide
        # which checkout another one's dependency of the same package resolves to.
        self.provider: dict[tuple[str, str, str], object] = {}  # -> a Copy, a path or None
        self.read: dict[object, _Checkout | None] = {}  # by checkout path, or a copy's ident
        self.depth_of: dict[object, int] = {}
        self.building: set[object] = set()
        self.followed: dict[str, str] = {}
        self.far: set[str] = set()
        self.followed_near: set[str] = set()
        self.capped = 0

    def _find(self, reader, caller: Path, declared: str, package: str, call):
        # By the caller too: which copy is installed can depend on who asks (a package's
        # own nested node_modules), and one caller's answer is never another's.
        key = (reader.lang, declared, package, str(caller))
        if key not in self.provider:
            try:
                direct = getattr(reader, "direct", None)
                path = direct(caller, package) if direct else None
                if path is not None:  # a path, not a name: that folder or nothing
                    found = self.siblings.known(path)
                    found = found if found and reader.holds(found, package) else None
                else:  # the installed copy first, else the one sibling that is it
                    found = installed.pick(self, reader, declared, package, caller, call)
            except Exception:  # noqa: BLE001 - one bad checkout is a package not followed
                found = None
            self.provider[key] = found
        return self.provider[key]

    def _room(self, depth: int) -> bool:
        """Direct dependencies and deeper ones are capped apart, so what a sibling
        depends on can never use up the repo's own allowance."""
        level = [
            c
            for c, d in self.depth_of.items()
            if (d == 1) == (depth == 1) and not isinstance(c, tuple)  # a tuple is a plain copy
        ]
        return len(level) < MAX_CHECKOUTS

    def checkout(self, reader, caller: Path, declared: str, package: str, depth: int, call=None):
        """The installed copy or checkout that is project ``declared`` and holds
        ``package``, read ``depth`` packages from the start; None when there is
        none, it cannot be read, or reading it would loop."""
        copy, root, child = installed.parts(self._find(reader, caller, declared, package, call))
        if child is None or child in self.building:
            return None
        got = self.read.get(child)
        if child in self.read and (got is None or got.depth <= depth):
            pass  # read already, at least as deeply as asked
        elif child not in self.read and (
            installed.full(self.read, copy, MAX_CHECKOUTS, depth, self.depth_of)
            if copy is not None and not copy.checkout
            else not self._room(depth)
        ):
            return None
        else:
            self.building.add(child)
            self.depth_of[child] = min(depth, self.depth_of.get(child, depth))
            try:
                where = (self.installed, copy, root, self.state_dir, self.session_id)
                got = _Checkout(self, root, installed.graph(*where), depth, copy=copy)
            except Exception:  # noqa: BLE001 - a sibling never breaks this repo's map
                got = None  # a sibling that cannot be read is a package not followed
            finally:
                self.building.discard(child)
            self.read[child] = got
        if got is not None:  # a reader may list a package under what holds it (a Go module)
            shown = getattr(reader, "group", str)(package)
            self.followed.setdefault(shown, got.name)
            if depth > 1 and shown not in self.followed_near:
                self.far.add(shown)
            elif depth == 1:
                self.followed_near.add(shown)
                self.far.discard(shown)
        return got


class _Checkout:
    """One checkout's graph with the sinks its calls into other packages reach
    folded in: what a definition in it reaches, at whatever depth is left."""

    def __init__(
        self,
        world: _World,
        root: Path,
        sym: Symbols,
        depth: int,
        own: tuple = (),
        copy: Copy | None = None,
    ) -> None:
        self.world, self.root, self.sym, self.depth, self.copy = world, root, sym, depth, copy
        self.name = copy.label if copy else root.name
        known = copy.declared if copy is not None else None
        # Only the repo itself may redirect a dependency (a Go ``replace``): Go ignores
        # the directive in a dependency, and so does this.
        self.declared = list(known) if known is not None else sib.declared(root, own=depth == 0)
        # A dependency's "test" folder is code like any other once something calls it.
        skip = is_test if depth == 0 else (lambda _path: False)
        mine = {*sym.sinks, *own}  # a sink this repo calls itself is never relabelled
        self.extra: list[Sink] = []  # sinks reached through other packages
        self.notes: dict[Sink, dict] = {}
        self.loose: dict[Node, dict[Out, str]] = {}  # node -> calls out not resolved, once each
        self.asked: set[str] = set()
        for call in sym.outs:
            if not skip(call[0]):
                self._follow(call, mine)
        self.graph = surface_flow.build(sym)
        self.at: dict[Node, list[tuple[str, int]]] = {}
        for path, caller, sink, line in [*sym.sinks, *self.extra]:
            if not skip(path):
                self.at.setdefault((path, caller), []).append((sink, line))
        self.useful = surface_flow.can_reach(self.graph, set(self.at))
        self._reach: dict[tuple, tuple | None] = {}

    def _provider(self, reader, package: str, call: Out):
        """The checkout to follow ``package`` into, or None when it is not followed."""
        self.asked.add(package)
        if self.depth >= MAX_DEPTH or len(self.asked) > MAX_PACKAGES:
            return None
        declared = reader.declares(self.declared, package)
        if declared is None:
            return None
        return self.world.checkout(reader, self.root, declared, package, self.depth + 1, call)

    def _note(self, node: Node, rows) -> None:
        kept = self.loose.setdefault(node, {})
        for call, why in rows:
            if len(kept) >= MAX_LOOSE:
                break
            kept.setdefault(call, why)

    def _follow(self, call: Out, mine: set[Sink]) -> None:
        path, caller, spec, name, line = call
        reader = beyond.for_path(path)
        package = there = found = None
        try:  # whatever a provider holds or a reader trips on, this repo's map is built
            package = reader.package(spec) if reader else None
            if package is None:
                return  # no reader for the language, or not a package after all
            there = self._provider(reader, package, call)
            found = there.reach(reader, package, spec, name) if there is not None else None
        except Exception:  # noqa: BLE001
            there = found = None
        if package is None:
            return
        if found is None:
            self._note((path, caller), [(call, NOT_FOLLOWED if there is None else UNRESOLVED)])
            return
        reaches, loose = found
        self._note((path, caller), loose)  # what the followed function could not follow
        for r in reaches:
            sink = (path, caller, r.sink, line)
            if sink in self.notes or sink in mine:
                continue
            deeper = there.notes.get((r.path, r.symbol, r.sink, r.line))
            self.extra.append(sink)
            self.notes[sink] = {
                "call": reader.shown(spec, name),
                "repo": deeper["repo"] if deeper else there.name,
                "path": deeper["path"] if deeper else r.path,
                "line": deeper["line"] if deeper else r.line,
                "hops": r.hops + (deeper["hops"] if deeper else 0),
                "through": [there.name, *(deeper["through"] if deeper else ())],
            }

    def _distinct(self, found: list[surface.Reach]) -> list[surface.Reach]:
        """One reach per sink name (the nearest: ``found`` is ranked), at most MAX_PER_CALL."""
        first: dict[str, surface.Reach] = {}
        for r in found:
            first.setdefault(r.sink, r)
        if len(first) > MAX_PER_CALL:
            self.world.capped += 1
        return list(first.values())[:MAX_PER_CALL]

    def reach(self, reader, package: str, spec: str, name: str) -> tuple | None:
        """``(sinks, calls out not resolved)`` below the definition ``spec``/``name``
        names here, or None when it names none."""
        key = (reader.lang, spec, name)
        if key not in self._reach:
            if self.copy is not None:  # a copy may know better than the caller who it is
                reader, package = self.copy.reader or reader, self.copy.package or package
            nodes = reader.locate(self.root, self.sym, package, spec, name)
            if nodes is None:  # not a call after all (a Go type conversion): nothing to count
                self._reach[key] = ([], [])
            elif not nodes:  # no definition here: perhaps one this checkout passes on
                self._reach[key] = None  # until answered: two facades may name each other
                self._reach[key] = redirect.follow(self, reader, package, spec, name)
            else:
                start = Entry(nodes[0][0], "", "", 0, nodes[0][1], tuple(nodes))
                sinks = self._distinct(surface.reach(start, self.graph, self.at, self.useful))
                seen = surface_flow.walk(start, self.graph, surface.MAX_VIA)
                loose = [row for n in seen for row in self.loose.get(n, {}).items()]
                self._reach[key] = (sinks, loose[:MAX_LOOSE])
        return self._reach[key]


def read(
    repo: Path, sym: Symbols, state_dir: Path, session_id: str | None = None, own: tuple = ()
) -> Beyond:
    """Follow ``sym.outs`` into the sibling checkouts that provide their packages.
    ``own`` are sinks of this repo found outside its graph (table uses)."""
    beyond.memo.clear()
    for reader in beyond.READERS:  # what a reader learned of one repo is not the next one's
        getattr(reader, "reset", lambda: None)()
    world = _World(repo, state_dir, session_id)
    home = _Checkout(world, repo, sym, 0, tuple(own))
    out = Beyond(home.extra, home.notes, dict(world.followed), capped=world.capped)
    out.depth, out.per_call = MAX_DEPTH, MAX_PER_CALL
    out.deferred, out.partial = world.installed.deferred, world.installed.partial
    mine = {_package(c) for c in sym.outs}  # packages this repo names itself
    out.far = {p for p in world.far if p not in mine}
    for rows in home.loose.values():
        for call, why in rows.items():
            package = _package(call)
            if package is None:
                continue
            if package not in mine:
                out.far.add(package)
            tally = out.not_followed if why == NOT_FOLLOWED else out.unresolved
            tally[package] = tally.get(package, 0) + 1
    beyond.memo.clear()
    return out
