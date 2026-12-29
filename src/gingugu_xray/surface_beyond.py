"""The attack-surface map's reach beyond the repo: a call into another package.

``surface`` walks one checkout's call graph, so a handler that hands its work to
another package looked like a handler that reaches nothing. This module follows
each such call (``Symbols.outs``) into the sibling checkout that provides the
package, and from there into the packages *that* checkout calls, ``MAX_DEPTH``
packages deep. The sinks reached come back as sinks of the call site in this
repo, each with a note saying where the sink really is and which checkouts the
path went through.

Nothing here knows a language. ``beyond.for_path`` gives the reader for the file
a call sits in; ``dep_scan`` says which package an import belongs to and whether
the checkout declares it; ``beyond.siblings`` says which sibling is that project.
A checkout may be followed from several languages at once.

- A call into a package that was not read - it is not a declared dependency,
  no single sibling provides it, its checkout cannot be read, it lies past
  ``MAX_DEPTH`` or ``MAX_CHECKOUTS``, or following it would loop back - is
  counted *not followed*.
- A call into a package that was read, to a name that is not a definition there,
  is counted *unresolved*.
- Both hold at every level: a followed function's own calls out are counted
  too, so "no sink listed" never reads as "no sink reached".

A sink this repo calls itself on the same line is never relabelled: the local
sink stands and the one from beyond is dropped. One call contributes at most
``MAX_PER_CALL`` distinct sinks, most dangerous first; a call cut short is
counted (``capped``).

Every sibling is read as any checkout is: untrusted, through the same guarded
git and the same caches.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import beyond, hook_common, surface, surface_flow
from .beyond import siblings as sib
from .lang import is_test
from .symbols import Symbols
from .symbols_model import Entry, Node, Out, Sink

MAX_DEPTH = 3  # packages deep: this repo's call is 1, what that package calls is 2...
MAX_CHECKOUTS = 8  # sibling checkouts read for one map
MAX_PER_CALL = 8  # sinks one call into a package contributes, most dangerous first
MAX_PACKAGES = 200  # distinct packages looked up among the siblings
MAX_LISTED = 50  # packages listed per count in the answer; the totals are whole
SHOWN = 8  # packages named per line of the text
NOT_FOLLOWED, UNRESOLVED = "not_followed", "unresolved"


@dataclass
class Beyond:
    sinks: list[Sink] = field(default_factory=list)
    notes: dict[Sink, dict] = field(default_factory=dict)  # the sink -> where it really is
    followed: dict[str, str] = field(default_factory=dict)  # package -> sibling folder
    not_followed: dict[str, int] = field(default_factory=dict)  # package not read -> calls
    unresolved: dict[str, int] = field(default_factory=dict)  # read, name not a definition
    capped: int = 0  # calls whose sinks were cut to MAX_PER_CALL

    def summary(self) -> dict:
        def ranked(counts: dict[str, int]) -> dict[str, int]:
            rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            return dict(rows[:MAX_LISTED])

        return {
            "followed": dict(sorted(self.followed.items())),
            "not_followed": ranked(self.not_followed),
            "not_followed_calls": sum(self.not_followed.values()),
            "not_followed_packages": len(self.not_followed),
            "unresolved": ranked(self.unresolved),
            "capped": self.capped,
            "depth": MAX_DEPTH,
        }


def enabled() -> bool:
    return os.environ.get("MEMORY_XRAY_BEYOND", "on").lower() not in ("0", "off", "false")


def hidden() -> bool:
    """``MEMORY_XRAY_BEYOND=names``: follow, but keep every sibling's folder, file
    and line out of the answer - for work whose output may be published while a
    sibling is private."""
    return os.environ.get("MEMORY_XRAY_BEYOND", "").lower() == "names"


def package_of(call: Out) -> str | None:
    """The package an out-call lands in, as ``dep_scan`` names it; None for a
    file whose language has no reader."""
    reader = beyond.for_path(call[0])
    return reader.package(call[2]) if reader else None


class _World:
    """The sibling checkouts one map may read, each read at most once."""

    def __init__(self, repo: Path, state_dir: Path, session_id: str | None) -> None:
        self.state_dir, self.session_id = state_dir, session_id
        self.siblings = sib.Siblings(repo)
        self.provider: dict[tuple[str, str], Path | None] = {}  # (language, package) -> checkout
        self.read: dict[Path, _Checkout | None] = {}
        self.building: set[Path] = set()
        self.followed: dict[str, str] = {}
        self.capped = 0

    def checkout(self, reader, declared: str, package: str, depth: int) -> _Checkout | None:
        """The checkout that is project ``declared`` and holds ``package``, read
        ``depth`` packages from the start; None when there is none, it cannot be
        read, or reading it would loop."""
        key = (reader.lang, package)
        if key not in self.provider:
            known = len(self.provider) < MAX_PACKAGES
            self.provider[key] = (
                self.siblings.provider(reader, declared, package) if known else None
            )
        child = self.provider[key]
        if child is None or child in self.building:
            return None
        got = self.read.get(child)
        if child in self.read and (got is None or got.depth <= depth):
            pass  # read already, at least as deeply as asked
        elif child not in self.read and len(self.read) >= MAX_CHECKOUTS:
            return None
        else:
            self.building.add(child)
            try:
                sym = hook_common.symbols(child, self.state_dir, self.session_id)
                got = _Checkout(self, child, sym, depth)
            except Exception:  # noqa: BLE001 - a sibling never breaks this repo's map
                got = None  # a sibling that cannot be read is a package not followed
            finally:
                self.building.discard(child)
            self.read[child] = got
        if got is not None:  # a reader may list a package under what holds it (a Go module)
            self.followed[getattr(reader, "group", str)(package)] = got.name
        return got


class _Checkout:
    """One checkout's graph with the sinks its calls into other packages reach
    folded in: what a definition in it reaches, at whatever depth is left."""

    def __init__(self, world: _World, root: Path, sym: Symbols, depth: int) -> None:
        self.world, self.root, self.name, self.sym, self.depth = world, root, root.name, sym, depth
        self.declared = sib.declared(root)
        own = set(sym.sinks)  # a sink this repo calls itself is never relabelled
        self.extra: list[Sink] = []  # sinks reached through other packages
        self.notes: dict[Sink, dict] = {}
        self.loose: dict[Node, list[tuple[Out, str]]] = {}  # node -> calls out not resolved
        for call in sym.outs:
            if not is_test(call[0]):
                self._follow(call, own)
        self.graph = surface_flow.build(sym)
        self.at: dict[Node, list[tuple[str, int]]] = {}
        for path, caller, sink, line in [*sym.sinks, *self.extra]:
            if not is_test(path):
                self.at.setdefault((path, caller), []).append((sink, line))
        self.useful = surface_flow.can_reach(self.graph, set(self.at))
        self._reach: dict[tuple, tuple | None] = {}

    def _provider(self, reader, package: str) -> _Checkout | None:
        """The checkout to follow ``package`` into, or None when it is not followed."""
        declared = reader.declares(self.declared, package)
        if declared is None or self.depth >= MAX_DEPTH:
            return None
        return self.world.checkout(reader, declared, package, self.depth + 1)

    def _follow(self, call: Out, own: set[Sink]) -> None:
        path, caller, spec, name, line = call
        reader = beyond.for_path(path)
        package = reader.package(spec) if reader else None
        if package is None:
            return  # no reader for the language, or not a package after all
        there = self._provider(reader, package)
        found = there.reach(reader, package, spec, name) if there is not None else None
        if found is None:
            why = NOT_FOLLOWED if there is None else UNRESOLVED
            self.loose.setdefault((path, caller), []).append((call, why))
            return
        reaches, loose = found
        if loose:  # what the followed function itself could not follow rides along
            self.loose.setdefault((path, caller), []).extend(loose)
        for r in reaches:
            sink = (path, caller, r.sink, line)
            if sink in self.notes or sink in own:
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
            nodes = reader.locate(self.root, self.sym, package, spec, name)
            if nodes is None:  # not a call after all (a Go type conversion): nothing to count
                self._reach[key] = ([], [])
            elif not nodes:
                self._reach[key] = None
            else:
                start = Entry(nodes[0][0], "", "", 0, nodes[0][1], tuple(nodes))
                sinks = self._distinct(surface.reach(start, self.graph, self.at, self.useful))
                seen = surface_flow.walk(start, self.graph, surface.MAX_VIA)
                loose = [row for n in seen for row in self.loose.get(n, ())]
                self._reach[key] = (sinks, loose)
        return self._reach[key]


def read(repo: Path, sym: Symbols, state_dir: Path, session_id: str | None = None) -> Beyond:
    """Follow ``sym.outs`` into the sibling checkouts that provide their packages."""
    world = _World(repo, state_dir, session_id)
    home = _Checkout(world, repo, sym, 0)
    out = Beyond(home.extra, home.notes, dict(world.followed), capped=world.capped)
    counted: set[Out] = set()  # a call out of a sibling counts once, however often reached
    for rows in home.loose.values():
        for call, why in rows:
            package = package_of(call)
            if call in counted or package is None:
                continue
            counted.add(call)
            tally = out.not_followed if why == NOT_FOLLOWED else out.unresolved
            tally[package] = tally.get(package, 0) + 1
    return out


def _named(counts: dict[str, int], show) -> str:
    rows = list(counts.items())
    more = f", +{len(rows) - SHOWN} more" if len(rows) > SHOWN else ""
    return ", ".join(f"{show(p)} ({n})" for p, n in rows[:SHOWN]) + more


def text(summary: dict, show) -> str:
    """One line for the map's text: what was followed and what was not."""
    parts = []
    if summary["followed"]:
        names = ", ".join(f"{show(p)} (in {show(r)})" for p, r in summary["followed"].items())
        parts.append(
            f"Calls into other packages followed into their checkout, "
            f"up to {summary['depth']} packages deep: {names}."
        )
    if summary["not_followed"]:
        parts.append(
            f"{summary['not_followed_calls']} calls leave into "
            f"{summary['not_followed_packages']} packages not read "
            f"(their sinks are not listed): {_named(summary['not_followed'], show)}."
        )
    if summary["unresolved"]:
        parts.append(
            "Calls into a package that was read, to a name that is not a definition there "
            f"(a value, or a re-export not followed): {_named(summary['unresolved'], show)}."
        )
    if summary["capped"]:
        parts.append(
            f"{summary['capped']} followed calls reach more sinks than the {MAX_PER_CALL} kept."
        )
    return " ".join(parts)
