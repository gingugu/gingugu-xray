"""The attack-surface map's reach beyond the repo: a call into another package.

``surface`` walks one checkout's call graph, so a handler that hands its work to
another package looked like a handler that reaches nothing. This module follows
each such call (``Symbols.outs``) into the sibling checkout that provides the
package, and from there into the packages *that* checkout calls, ``MAX_DEPTH``
packages deep. The sinks reached come back as sinks of the call site in this
repo, each with a note saying where the sink really is and which checkouts the
path went through.

- Which sibling provides a package is ``surface_siblings``' rule: the caller
  declares the dependency, exactly one sibling is that project and holds the
  package. Nothing installed is read.
- ``pkg.mod.fn`` resolves to the definition ``fn`` in the sibling's ``pkg/mod.py``;
  a class resolves to its own ``__init__``. A name the package re-exports from
  another module, or a class that only inherits its ``__init__``, is not a
  definition to start from: the call is counted *unresolved*.
- A call into a package that was not read - it is not a declared dependency,
  no single sibling provides it, its checkout cannot be read, it lies past
  ``MAX_DEPTH`` or ``MAX_CHECKOUTS``, or
  following it would loop back - is counted *not followed*. That holds at every
  level: a followed function's own calls out are counted too, so "no sink
  listed" never reads as "no sink reached".

A sink this repo calls itself on the same line is never relabelled: the local
sink stands and the one from beyond is dropped. One call contributes at most
``MAX_PER_CALL`` distinct sinks, most dangerous first; a call cut short is
counted (``capped``).

Every sibling is read as any checkout is: untrusted, through the same guarded
git and the same caches. Python only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import hook_common, surface, surface_flow, surface_siblings
from .lang import is_test
from .symbols import Symbols
from .symbols_model import Node, Out, Sink

MAX_DEPTH = 3  # packages deep: this repo's call is 1, what that package calls is 2...
MAX_CHECKOUTS = 8  # sibling checkouts read for one map
MAX_PER_CALL = 8  # sinks one call into a package contributes, most dangerous first
MAX_PACKAGES = 200  # distinct packages looked up among the siblings
MAX_LISTED = 50  # packages listed per count in the answer; the totals are whole
SHOWN = 8  # packages named per line of the text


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


def _module(path: str) -> str | None:
    """``src/pkg/mod.py`` -> ``pkg.mod``; ``pkg/__init__.py`` -> ``pkg``."""
    if not path.endswith(".py"):
        return None
    parts = path[:-3].split("/")
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts and all(p.isidentifier() for p in parts) else None


class _World:
    """The sibling checkouts one map may read, each read at most once."""

    def __init__(self, repo: Path, state_dir: Path, session_id: str | None) -> None:
        self.state_dir, self.session_id = state_dir, session_id
        self.siblings = surface_siblings.Siblings(repo)
        self.provider: dict[str, Path | None] = {}
        self.read: dict[Path, _Checkout | None] = {}
        self.building: set[Path] = set()
        self.followed: dict[str, str] = {}
        self.capped = 0

    def checkout(self, pkg: str, depth: int) -> _Checkout | None:
        """The checkout providing ``pkg``, read ``depth`` packages from the start;
        None when there is none, it cannot be read, or reading it would loop."""
        if pkg not in self.provider:
            known = len(self.provider) < MAX_PACKAGES
            self.provider[pkg] = self.siblings.provider(pkg) if known else None
        child = self.provider[pkg]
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
        if got is not None:
            self.followed[pkg] = got.name
        return got


class _Checkout:
    """One checkout's graph with the sinks its calls into other packages reach
    folded in: what a definition in it reaches, at whatever depth is left."""

    def __init__(self, world: _World, root: Path, sym: Symbols, depth: int) -> None:
        self.name, self.sym, self.depth = root.name, sym, depth
        self.declared, self.world = surface_siblings.declared(root), world
        own = {s for s in sym.sinks}  # a sink this repo calls itself is never relabelled
        self.modules = {m: p for p in sym.defs if not is_test(p) and (m := _module(p))}
        self.extra: list[Sink] = []  # sinks reached through other packages
        self.notes: dict[Sink, dict] = {}
        self.loose: dict[Node, list[tuple[Out, str]]] = {}  # node -> calls out not resolved
        for call in sym.outs:
            if not is_test(call[0]):
                self._follow(world, call, own)
        self.graph = surface_flow.build(sym)
        self.at: dict[Node, list[tuple[str, int]]] = {}
        for path, caller, sink, line in [*sym.sinks, *self.extra]:
            if not is_test(path):
                self.at.setdefault((path, caller), []).append((sink, line))
        self.useful = surface_flow.can_reach(self.graph, set(self.at))
        self._reach: dict[str, tuple | None] = {}

    def _follow(self, world: _World, call: Out, own: set[Sink]) -> None:
        path, caller, dotted, line = call
        pkg = dotted.partition(".")[0]
        wanted = self.depth < MAX_DEPTH and pkg.lower() in self.declared
        there = world.checkout(pkg, self.depth + 1) if wanted else None
        found = there.reach(dotted) if there is not None else None
        if found is None:
            why = "not_followed" if there is None else "unresolved"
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
                "call": dotted,
                "repo": deeper["repo"] if deeper else there.name,
                "path": deeper["path"] if deeper else r.path,
                "line": deeper["line"] if deeper else r.line,
                "hops": r.hops + (deeper["hops"] if deeper else 0),
                "through": [there.name, *(deeper["through"] if deeper else ())],
            }

    def _node(self, dotted: str) -> Node | None:
        parts = dotted.split(".")
        for cut in range(len(parts) - 1, 0, -1):  # the longest module name first
            path = self.modules.get(".".join(parts[:cut]))
            if path is None:
                continue
            defs, qual = self.sym.defs[path], ".".join(parts[cut:])
            if qual not in defs:
                return None
            init = f"{qual}.__init__"  # calling a class runs its __init__
            if defs[qual][0] != "class":
                return (path, qual)
            return (path, init) if init in defs else None  # an inherited one: not resolved
        return None

    def _distinct(self, found: list[surface.Reach]) -> list[surface.Reach]:
        """One reach per sink name (the nearest: ``found`` is ranked), at most MAX_PER_CALL."""
        first: dict[str, surface.Reach] = {}
        for r in found:
            first.setdefault(r.sink, r)
        if len(first) > MAX_PER_CALL:
            self.world.capped += 1
        return list(first.values())[:MAX_PER_CALL]

    def reach(self, dotted: str) -> tuple[list[surface.Reach], list[tuple[Out, str]]] | None:
        """``(sinks, calls out not resolved)`` below ``dotted``, or None when the
        name is not a definition here."""
        if dotted not in self._reach:
            node = self._node(dotted)
            if node is None:
                self._reach[dotted] = None
            else:
                start = surface_flow.from_node(node)
                sinks = self._distinct(surface.reach(start, self.graph, self.at, self.useful))
                seen = surface_flow.walk(start, self.graph, surface.MAX_VIA)
                loose = [row for n in seen for row in self.loose.get(n, ())]
                self._reach[dotted] = (sinks, loose)
        return self._reach[dotted]


def read(repo: Path, sym: Symbols, state_dir: Path, session_id: str | None = None) -> Beyond:
    """Follow ``sym.outs`` into the sibling checkouts that provide their packages."""
    world = _World(repo, state_dir, session_id)
    home = _Checkout(world, repo, sym, 0)
    out = Beyond(home.extra, home.notes, dict(world.followed), capped=world.capped)
    counted: set[Out] = set()  # a call out of a sibling counts once, however often reached
    for rows in home.loose.values():
        for call, why in rows:
            if call in counted:
                continue
            counted.add(call)
            tally = out.not_followed if why == "not_followed" else out.unresolved
            pkg = call[2].partition(".")[0]
            tally[pkg] = tally.get(pkg, 0) + 1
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
            f"(a re-export, or a value): {_named(summary['unresolved'], show)}."
        )
    if summary["capped"]:
        parts.append(
            f"{summary['capped']} followed calls reach more sinks than the {MAX_PER_CALL} kept."
        )
    return " ".join(parts)
