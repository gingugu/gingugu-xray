"""A name a checkout only passes on: a facade's re-export of another package.

``pub use other::f`` in crate ``facade`` makes ``facade::f`` a call into ``other``.
The reader says so (``Reader.redirect``), and the follow goes on from the facade
as its own call out would: by what the *facade* declares, at the depth it has left.
"""

from __future__ import annotations

MAX_CHAIN = 4  # facades one name is passed through


def follow(checkout, reader, package: str, spec: str, name: str) -> tuple | None:
    """``(sinks, calls out not resolved)`` behind a name ``checkout`` only passes on,
    or None when it passes nothing on. The notes for those sinks are left on
    ``checkout`` so its caller finds where each really is."""
    world = checkout.world
    passed = getattr(world, "passed", 0)
    if passed >= MAX_CHAIN:  # two facades may hand a name back and forth, longer each time
        return None
    world.passed = passed + 1
    try:
        return _follow(checkout, reader, package, spec, name)
    finally:
        world.passed = passed


def _follow(checkout, reader, package: str, spec: str, name: str) -> tuple | None:
    ask = getattr(reader, "redirect", None)
    to = ask(checkout.root, checkout.sym, package, spec, name) if ask else None
    onward = reader.package(to[0]) if to else None
    if not onward:
        return None
    there = checkout._provider(reader, onward, ("", "", to[0], to[1], 0))
    found = there.reach(reader, onward, *to) if there is not None else None
    if found is None:
        return None
    for r in found[0]:
        deeper = there.notes.get((r.path, r.symbol, r.sink, r.line))
        checkout.notes.setdefault(
            (r.path, r.symbol, r.sink, r.line),
            {
                "repo": deeper["repo"] if deeper else there.name,
                "path": deeper["path"] if deeper else r.path,
                "line": deeper["line"] if deeper else r.line,
                "hops": r.hops + (deeper["hops"] if deeper else 0),
                "through": [there.name, *(deeper["through"] if deeper else ())],
            },
        )
    return found
